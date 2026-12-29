"""Sarvam Managed Agents — the hosted harness for the Nutrition research agent (B6).

Contract our worker needs (ResearchAgent protocol):
    start_session() -> session_id
    stream_turn(session_id, text) -> Iterator[event dict]
    submit_tool_results(session_id, request_id, results) -> Iterator[event dict]   # continuation stream
    reattach(session_id) -> Iterator[event dict] | None       # pending function-call request after a crash, if any

Events we act on (docs: managed-agents/features/streaming-and-events, function-tools; spike s07):
    {"type": "text-delta", "delta": "..."}                    # ignored for storage (model text is never stored)
    {"type": "data-function-call-request",
     "data": {"requestId": "...", "expiresAt": "...", "calls": [{"toolCallId", "name", "arguments"}]}}
A turn that ends with a function-call request is paused until we submit ALL results once.

`ManagedAgentsClient` wraps the `sarvam-managed-agents` SDK. UNVERIFIED until spike s07 runs with a key:
  * the SDK method that submits tool results (s07 looks for `submit_tool_results` on the session or on
    session.turns and records `sdk_surface`) and its kwarg names (request_id / results);
  * re-attaching to an existing session by id (`agent.sessions.get(id)`) and reading a pending request.
Both are isolated in this file; everything else is tested against a scripted fake.
"""
from __future__ import annotations

import os
from typing import Any, Iterator, Protocol

from app.providers.resilience import ProviderError, breaker, guarded_iter

PROVIDER = "sarvam_managed_agent"


class ResearchAgent(Protocol):
    agent_version: str | None

    def start_session(self) -> str: ...

    def stream_turn(self, session_id: str, text: str) -> Iterator[dict]: ...

    def submit_tool_results(self, session_id: str, request_id: str, results: list[dict]) -> Iterator[dict]: ...

    def reattach(self, session_id: str) -> Iterator[dict] | None: ...


def as_event(ev: Any) -> dict:
    """SDK events may be objects or dicts; normalise to a dict with `type`."""
    if isinstance(ev, dict):
        return ev
    d = getattr(ev, "model_dump", None)
    if callable(d):
        return d()
    return dict(getattr(ev, "__dict__", {}) or {"type": "unknown", "repr": repr(ev)})


class ManagedAgentsClient:
    """Thin adapter over the SDK. Network/SDK failures become retryable ProviderErrors (task retries the step
    and re-attaches with the session id saved in ai_task_steps.external_ref)."""

    def __init__(self, agent_id: str, *, agent_version: str | None = None, sdk: Any = None):
        if sdk is None:
            try:
                from sarvam_managed_agents import SarvamManagedAgents
            except ImportError as e:            # pragma: no cover - optional dependency
                raise RuntimeError("pip install sarvam-managed-agents") from e
            base = os.environ.get("SARVAM_MANAGED_AGENTS_BASE_URL")
            sdk = SarvamManagedAgents(**({"base_url": base} if base else {}))
        self.sdk, self.agent_id, self.agent_version = sdk, agent_id, agent_version
        self._sessions: dict[str, Any] = {}

    # --- admin (deploy script) ---
    def request(self, method: str, path: str, **kw) -> Any:
        out = self.sdk.request(method, path, **kw)
        return out if isinstance(out, (dict, list)) else getattr(out, "json", lambda: out)()

    # --- sessions ---
    def _agent(self):
        return self.sdk.agents.get(self.agent_id)

    def _session(self, session_id: str):
        s = self._sessions.get(session_id)
        if s is None:
            sessions = self._agent().sessions
            getter = getattr(sessions, "get", None) or getattr(sessions, "retrieve", None)   # UNVERIFIED
            if getter is None:
                raise ProviderError(PROVIDER, "SDK cannot re-open a session by id (see s07 sdk_surface)")
            s = self._sessions[session_id] = getter(session_id)
        return s

    def start_session(self) -> str:
        def create():
            try:
                return self._agent().sessions.create()
            except Exception as e:              # noqa: BLE001 - SDK raises its own types
                raise ProviderError(PROVIDER, f"create session: {e}") from e
        s = breaker(PROVIDER).call(create)      # B9: per-provider breaker (cause chain decides if it trips)
        sid = str(getattr(s, "id", None) or s["id"])
        self._sessions[sid] = s
        return sid

    def _iter(self, cm) -> Iterator[dict]:
        return guarded_iter(PROVIDER, lambda: self._iter_raw(cm))    # B9: breaker around the event stream

    def _iter_raw(self, cm) -> Iterator[dict]:
        try:
            if hasattr(cm, "__enter__"):
                with cm as stream:
                    for ev in stream:
                        yield as_event(ev)
            else:
                for ev in cm if hasattr(cm, "__iter__") and not isinstance(cm, (dict, str, bytes)) else [cm]:
                    yield as_event(ev)
        except ProviderError:
            raise
        except Exception as e:                  # noqa: BLE001
            raise ProviderError(PROVIDER, f"stream: {e}") from e

    def stream_turn(self, session_id: str, text: str) -> Iterator[dict]:
        return self._iter(self._session(session_id).turns.stream(input=text))

    def submit_tool_results(self, session_id: str, request_id: str, results: list[dict]) -> Iterator[dict]:
        s = self._session(session_id)
        fn = getattr(s, "submit_tool_results", None) or getattr(s.turns, "submit_tool_results", None)  # UNVERIFIED
        if fn is None:
            raise ProviderError(PROVIDER, "submit_tool_results not found on the SDK session (see s07)")
        return self._iter(fn(request_id=request_id, results=results))

    def reattach(self, session_id: str) -> Iterator[dict] | None:
        """Pending function-call request of a paused turn, if the SDK exposes it (UNVERIFIED). None = unknown;
        the harness then starts a new turn in the same session (the agent keeps its history)."""
        s = self._session(session_id)
        pending = getattr(s, "pending_function_call_request", None)
        if callable(pending):
            ev = pending()
            return iter([as_event(ev)]) if ev else None
        return None


def default_research_agent() -> ManagedAgentsClient | None:
    """Enabled when SARVAM_API_KEY and BITEME_RESEARCH_AGENT_ID (a deployed agent — see
    scripts/deploy_research_agent.py) are set and the SDK is installed. Otherwise None: unknown dishes keep their
    labelled estimate and no research task is started."""
    agent_id = os.environ.get("BITEME_RESEARCH_AGENT_ID")
    if not (agent_id and os.environ.get("SARVAM_API_KEY")):
        return None
    try:
        return ManagedAgentsClient(agent_id, agent_version=os.environ.get("BITEME_RESEARCH_AGENT_VERSION"))
    except RuntimeError:
        return None
