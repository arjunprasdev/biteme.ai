"""Privacy guard for everything that crosses to the hosted agent (B6 invariant: no user identifiers).

Jobs carry only dish, portion and region_key. Every function-call argument the agent sends back is checked
before a tool runs; anything that looks like a user identifier is refused (the tool is not executed)."""
from __future__ import annotations

import re
from typing import Any

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[a-z]{2,}", re.I)
_PHONE = re.compile(r"(?:\+?\d[\s\-()]?){10,}")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}")
_URL = re.compile(r"^https?://", re.I)
FORBIDDEN_KEYS = frozenset({"user_id", "userid", "user", "uid", "email", "phone", "mobile", "address", "profile",
                            "account", "device_id", "session_user", "auth", "token", "jwt"})
JOB_KEYS = frozenset({"dish", "portion", "region_key"})


def identifier_problems(value: Any, path: str = "args") -> list[str]:
    """Paths of values that look like user identifiers (UUIDs, e-mails, phone numbers, tokens, id-ish keys).
    URLs are allowed (citations) but checked for e-mails/UUIDs inside the query string as well."""
    out: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            if str(k).lower() in FORBIDDEN_KEYS:
                out.append(f"{path}.{k}")
            out += identifier_problems(v, f"{path}.{k}")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            out += identifier_problems(v, f"{path}[{i}]")
    elif isinstance(value, str):
        s = value if not _URL.match(value) else value.split("?", 1)[-1] if "?" in value else ""
        if _UUID.search(s) or _EMAIL.search(s) or _JWT.search(s) or _PHONE.search(s):
            out.append(path)
    return out


def assert_job_clean(job: dict) -> dict:
    """The job payload itself: exactly dish/portion/region_key, no identifier-like values."""
    extra = set(job) - JOB_KEYS
    if extra:
        raise ValueError(f"research job has non-allowed keys: {sorted(extra)}")
    bad = identifier_problems(job, "job")
    if bad:
        raise ValueError(f"research job contains identifier-like values: {bad}")
    return job


# ---------------------------------------------------------------- B9: outbound boundary check
_RESULT_PATTERNS = (_UUID, _EMAIL, _JWT)


class PrivacyViolation(ValueError):
    """An outbound payload to the hosted agent looked like it contained a user identifier. Never retried."""
    code = "privacy_violation"


def outbound_problems(text: str) -> list[str]:
    """Checks for serialised tool results (food-graph data): UUIDs, e-mails and tokens. Phone-like digit runs
    are not checked here (nutrient lists can contain long digit sequences); job text gets the full check."""
    return [p.pattern[:20] for p in _RESULT_PATTERNS if p.search(text or "")]


class PrivacyGuardedAgent:
    """Wraps the research agent at the provider boundary (installed by build_runtime). Every byte we send to the
    hosted agent passes through here:
      * stream_turn text  → must parse as a clean job (only dish/portion/region_key[, continue]) — full check;
      * tool results      → serialised outputs must not contain UUIDs / e-mails / tokens.
    A violation raises PrivacyViolation before anything is sent; `violations` counts them for tests/ops."""

    def __init__(self, inner):
        self._inner = inner
        self.violations = 0

    def __getattr__(self, name):
        return getattr(self._inner, name)

    @property
    def __wrapped__(self):
        return self._inner

    def _fail(self, msg: str):
        self.violations += 1
        raise PrivacyViolation(msg)

    def stream_turn(self, session_id: str, text: str):
        import json
        try:
            job = json.loads(text)
        except ValueError:
            self._fail("agent turn text is not a JSON job")
        if not isinstance(job, dict):
            self._fail("agent turn text is not a JSON object")
        job = {k: v for k, v in job.items() if k != "continue"}
        try:
            assert_job_clean(job)
        except ValueError as e:
            self._fail(str(e))
        return self._inner.stream_turn(session_id, text)

    def submit_tool_results(self, session_id: str, request_id: str, results: list[dict]):
        for r in results or []:
            bad = outbound_problems(str(r.get("output", "")))
            if bad:
                self._fail(f"tool result {r.get('toolCallId')} contains identifier-like values: {bad}")
        return self._inner.submit_tool_results(session_id, request_id, results)
