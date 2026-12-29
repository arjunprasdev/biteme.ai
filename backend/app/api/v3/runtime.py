"""Wires B3 into a FastAPI app.

    from app.api.v3.runtime import install_v3
    install_v3(app)                     # in v1 app/main.py, after the v1 routers

`install_v3` mounts the task + action routers, builds the runner/executor/senders, and — when
BITEME_INPROC_WORKER=1 (default) — starts a task worker thread and an outbox dispatch thread in the
API process (matches v1's in-process scheduler). For separate workers set BITEME_INPROC_WORKER=0 and run
`python -m app.workers.task_worker`.

Services (all optional; pass real v1 adapters when merging):
  resolver_factory(conn) -> NutritionResolver     menu_reader (read_page/read_text)
  menu_ranker(conn, user_id, items, input)         targets_for(conn, user_id, goal_type) -> targets
  validate_targets(conn, user_id, type, targets)   push_client.send(subscription, payload)
  habit_rebuild(conn, user_id)
"""
from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI

# importing registers handlers and task kinds
import app.actions.handlers.followups  # noqa: F401
import app.actions.handlers.intake  # noqa: F401
import app.actions.handlers.menu  # noqa: F401
import app.actions.handlers.misc  # noqa: F401
import app.actions.handlers.profile  # noqa: F401
import app.actions.handlers.personal  # noqa: F401  (B8)
import app.tasks.precompute_picks  # noqa: F401  (B8)
import app.actions.handlers.reco  # noqa: F401
import app.tasks.log_draft  # noqa: F401
import app.tasks.menu_review  # noqa: F401
import app.tasks.recommend  # noqa: F401
import app.tasks.assistant_turn  # noqa: F401
import app.tasks.resolve_dish  # noqa: F401
import app.tasks.voice_turn  # noqa: F401
from app.actions.executor import ActionExecutor
from app.core.settings_v3 import V3Settings, get_settings
from app.db.conn_v3 import ConnFactory, connect, factory_for
from app.services.outbox.dispatcher import Sender, habits_rebuild_sender, push_sender, run_dispatch_cycle
from app.tasks.runner import TaskRunner

log = logging.getLogger("biteme.v3")


@dataclass
class V3Runtime:
    settings: V3Settings
    factory: ConnFactory
    runner: TaskRunner
    executor: ActionExecutor
    senders: dict[str, Sender]
    services: dict[str, Any]
    _stop: threading.Event = field(default_factory=threading.Event)
    _threads: list[threading.Thread] = field(default_factory=list)

    def start_background(self) -> None:
        s = self.settings
        t1 = threading.Thread(target=self.runner.run_forever, args=(self._stop, s.worker_poll_seconds),
                              daemon=True, name="v3-task-worker")

        def dispatch_loop():
            while not self._stop.wait(s.dispatch_interval_seconds):
                try:
                    run_dispatch_cycle(self.factory, self.senders, services=self.services)
                except Exception:
                    log.exception("dispatch cycle failed")
        t2 = threading.Thread(target=dispatch_loop, daemon=True, name="v3-dispatcher")
        self._threads = [t1, t2]
        for t in self._threads:
            t.start()

    def stop_background(self, timeout: float = 5.0) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout)
        sink = self.services.get("usage_sink")
        if sink is not None:
            sink.stop(timeout)                                # B9: drain usage rows on shutdown


def build_runtime(settings: V3Settings | None = None, *, dsn: str | None = None,
                  services: dict[str, Any] | None = None) -> V3Runtime:
    s = settings or get_settings()
    factory = factory_for(dsn) if dsn else connect
    svc: dict[str, Any] = dict(services or {})
    runner = TaskRunner(factory, services=svc, lease_seconds=s.lease_seconds, heartbeat_seconds=s.heartbeat_seconds)
    executor = ActionExecutor(svc, undo_seconds=s.undo_seconds)
    svc.setdefault("runner", runner)
    svc.setdefault("executor", executor)
    _assistant_services(svc)
    _menu_services(svc)
    _research_services(svc)
    _voice_services(svc)
    if "ip_geo" not in svc:                                   # B8: IP geolocation (None unless configured)
        from app.services.personal.location import default_ip_geo
        svc["ip_geo"] = default_ip_geo()
    _ops_services(svc, factory)                               # B9: privacy guard, metering, rate limits
    senders: dict[str, Sender] = {}
    if svc.get("push_client") is not None:
        senders["push"] = push_sender(svc["push_client"])
    senders["analytics"] = habits_rebuild_sender(_habit_rebuild(svc.get("habit_rebuild")))   # B8: always
    return V3Runtime(settings=s, factory=factory, runner=runner, executor=executor, senders=senders, services=svc)


def _assistant_services(svc: dict[str, Any]) -> None:
    """B4: chat model, router and the recommendation critic. All optional — without SARVAM_API_KEY the
    assistant still runs the heuristic fast path and the verifier runs rules only."""
    import os

    from app.assistant.router import Router
    from app.providers.sarvam_chat import default_chat
    from app.services.reco.critic import make_critic
    from app.core import usage
    if "chat" not in svc:
        svc["chat"] = default_chat()
    svc["chat"] = usage.metered(svc["chat"], "chat") if _metering_on() else svc["chat"]   # B9: before the critic
    if "router" not in svc:
        decisions = None
        if os.environ.get("BITEME_ROUTER_MODE", "heuristics") == "decisions" and os.environ.get("SARVAM_API_KEY"):
            from app.providers.sarvam_decisions import DecisionsClient
            decisions = usage.MeteredDecisions(DecisionsClient()) if _metering_on() else DecisionsClient()
        svc["router"] = Router(decisions=decisions)
    if "reco_critic" not in svc and svc.get("chat") is not None and \
            os.environ.get("BITEME_RECO_CRITIC", "1").lower() in ("1", "true", "on", "yes"):
        svc["reco_critic"] = make_critic(svc["chat"])


def _menu_services(svc: dict[str, Any]) -> None:
    """B5: Document AI Extract + image store. Both optional — without them photo menus use the v1 OCR hook
    (services["menu_reader"]). `menu_classifier` / `menu_fast_reader` stay unset unless the B0 s06/s08
    spikes approve them (see HANDOFF-B5)."""
    from app.providers.sarvam_docai import default_docai
    from app.services.menu.store import default_image_store
    if "docai" not in svc:
        svc["docai"] = default_docai()
    if "image_store" not in svc:
        svc["image_store"] = default_image_store()


def _research_services(svc: dict[str, Any]) -> None:
    """B6: the hosted Nutrition research agent (Managed Agents) + the page fetcher that verifies published panels.
    Without BITEME_RESEARCH_AGENT_ID / SARVAM_API_KEY unknown dishes keep their labelled estimate and no research
    task is started."""
    from app.providers.sarvam_managed_agents import default_research_agent
    from app.providers.web_fetch import PageFetcher
    if "research_agent" not in svc:
        svc["research_agent"] = default_research_agent()
    if "page_fetcher" not in svc and svc.get("research_agent") is not None:
        svc["page_fetcher"] = PageFetcher()


def _metering_on() -> bool:
    return os.environ.get("BITEME_USAGE_METERING", "1").lower() not in ("0", "false", "off", "no")


def _ops_services(svc: dict[str, Any], factory) -> None:
    """B9: (1) privacy guard on everything sent to the hosted research agent, (2) usage metering proxies around
    every provider (real or fake) + the async ai_usage writer, (3) the per-user rate limiter. A services dict
    may pre-set `rate_limiter: None` / `usage_sink: None` to disable them (evals do)."""
    from app.core import usage
    from app.core.ratelimit import RateLimiter
    from app.services.research.guard import PrivacyGuardedAgent
    agent = svc.get("research_agent")
    if agent is not None and not _wrapped_by(agent, PrivacyGuardedAgent):
        svc["research_agent"] = PrivacyGuardedAgent(agent)
    usage.meter_services(svc)
    if "usage_sink" not in svc:
        svc["usage_sink"] = usage.UsageSink(factory) if _metering_on() else None
    if svc["usage_sink"] is not None:
        usage.set_sink(svc["usage_sink"])
    svc.setdefault("rate_limiter", RateLimiter(factory))


def _wrapped_by(obj, cls) -> bool:
    for _ in range(5):
        if isinstance(obj, cls):
            return True
        obj = getattr(obj, "__wrapped__", None) if not isinstance(obj, dict) else None
        if obj is None:
            return False
    return False


def _habit_rebuild(v1_rebuild):
    """B8: v1 habit builder (MERGE: services["habit_rebuild"]) + context preferences, then fresh home picks."""
    from app.services.personal import context_prefs, home_picks

    def rebuild(conn, user_id):
        if v1_rebuild is not None:
            v1_rebuild(conn, user_id)
        context_prefs.rebuild(conn, user_id)
        home_picks.after_change(conn, user_id, "habits_rebuild")
    return rebuild


def _voice_services(svc: dict[str, Any]) -> None:
    """B7: realtime STT, streaming TTS, Translate/LID and the pre-rendered ack store. All optional — without
    SARVAM_API_KEY the Voice Lounge still works with typed/text-injected turns (no audio)."""
    from app.providers.sarvam_stt import default_stt
    from app.providers.sarvam_text import default_translator
    from app.providers.sarvam_tts import default_tts
    from app.voice.acks import AckStore
    if "translator" not in svc:
        svc["translator"] = default_translator()
    if "stt" not in svc:
        svc["stt"] = default_stt()
    if "tts" not in svc:
        svc["tts"] = default_tts()
    if "ack_store" not in svc:
        svc["ack_store"] = AckStore(svc.get("tts"), svc.get("translator"))


def install_v3(app: FastAPI, runtime: V3Runtime | None = None, *, include_internal: bool = False) -> V3Runtime:
    from app.api.v3 import actions, assistant, internal, personal, tasks, voice
    from app.core.obs import RequestContextMiddleware
    rt = runtime or build_runtime()
    app.state.v3 = rt
    if not getattr(app.state, "biteme_request_ctx", False):    # B9: X-Request-Id + request_id in every log line
        app.add_middleware(RequestContextMiddleware)
        app.state.biteme_request_ctx = True
    app.include_router(tasks.router)
    app.include_router(actions.router)
    app.include_router(assistant.router)
    app.include_router(voice.router)
    app.include_router(personal.router)
    if include_internal:
        app.include_router(internal.router)
    if rt.settings.inproc_worker:
        app.router.on_startup.append(rt.start_background)
        app.router.on_shutdown.append(rt.stop_background)
    return rt
