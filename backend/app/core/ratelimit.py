"""Per-user rate limits on AI routes (B9). Fixed windows counted in Postgres (`rate_limit_counters`, 012), so
limits hold across API processes and instances without Redis (ARCHITECTURE-v3.1 §scale: "Per-user rate limit
on AI routes"; Redis is the scale-stage option).

Buckets and defaults (per user; "count/window_seconds", comma-separated = all must hold):
    assistant      POST /api/assistant/turn                                   20/60, 400/86400
    ai_action      POST /api/actions/{AI action}  (model/resolver work)         30/60, 600/86400
    menu_scan      POST /api/actions/start_menu_review (Document AI pages)       6/60,  60/86400
    voice_session  WS /api/voice/stream connect                                10/60, 100/86400
    voice_turn     each utterance inside a voice session                       30/60, 1000/86400
Override one bucket with BITEME_RL_<BUCKET> (e.g. BITEME_RL_MENU_SCAN="2/60"); disable all with
BITEME_RATE_LIMIT_ENABLED=0. Denied attempts are counted too (a client hammering a closed window stays
closed). DB errors fail OPEN (logged): availability of the app beats strictness of a limiter.

HTTP: 429 {"error": {"code": "rate_limited", "message", "retryable": true,
                     "details": {"bucket", "limit", "window_s", "retry_after_s"}}} + `Retry-After` header.
Voice: session connect → close code 4429; a turn → `voice.error {code: "rate_limited", retry_after_s}`.
"""
from __future__ import annotations

import logging
import math
import os
import time
from dataclasses import dataclass
from typing import Any

from fastapi.responses import JSONResponse

from app.core import obs

log = logging.getLogger("biteme.ratelimit")

DEFAULTS: dict[str, str] = {
    "assistant": "20/60,400/86400",
    "ai_action": "30/60,600/86400",
    "menu_scan": "6/60,60/86400",
    "voice_session": "10/60,100/86400",
    "voice_turn": "30/60,1000/86400",
}
# Actions that run models, the resolver or start AI tasks. Everything else (undo, profile, memory CRUD,
# navigation, day reads) is cheap and not limited here.
AI_ACTIONS: dict[str, str] = {
    "recommend_meals": "ai_action", "make_it_fit": "ai_action", "compare": "ai_action", "what_if": "ai_action",
    "resolve_nutrition": "ai_action", "explain_dish": "ai_action", "draft_log": "ai_action",
    "verify_menu": "ai_action",
    "start_menu_review": "menu_scan",
}


def parse(spec: str) -> list[tuple[int, int]]:
    """"20/60,400/86400" → [(20, 60), (400, 86400)]. Invalid parts raise ValueError."""
    out = []
    for part in (spec or "").split(","):
        part = part.strip()
        if not part:
            continue
        n, _, w = part.partition("/")
        n_i, w_i = int(n), int(w)
        if n_i < 0 or w_i <= 0:
            raise ValueError(f"bad rate limit {part!r}")
        out.append((n_i, w_i))
    return out


def enabled() -> bool:
    return os.environ.get("BITEME_RATE_LIMIT_ENABLED", "1").lower() not in ("0", "false", "off", "no")


def limits_for(bucket: str) -> list[tuple[int, int]]:
    return parse(os.environ.get(f"BITEME_RL_{bucket.upper()}") or DEFAULTS.get(bucket, ""))


@dataclass
class Decision:
    allowed: bool
    bucket: str
    limit: int | None = None
    window_s: int | None = None
    remaining: int | None = None
    retry_after_s: int = 0

    def response(self) -> JSONResponse:
        return JSONResponse(status_code=429, headers={"Retry-After": str(self.retry_after_s)}, content={"error": {
            "code": "rate_limited", "message": "Too many requests — please wait a moment.", "retryable": True,
            "details": {"bucket": self.bucket, "limit": self.limit, "window_s": self.window_s,
                        "retry_after_s": self.retry_after_s}}})


class RateLimiter:
    def __init__(self, factory, *, clock=time.time):
        self.factory, self.clock = factory, clock

    def check(self, user_id: Any, bucket: str) -> Decision:
        lim = limits_for(bucket)
        if not lim:
            return Decision(True, bucket)
        now = self.clock()
        starts = [math.floor(now / w) * w for _, w in lim]
        try:
            with self.factory() as c:
                rows = c.execute(
                    """insert into public.rate_limit_counters (user_id, bucket, window_secs, window_start, count)
                       select %s, %s, w, to_timestamp(s), 1 from unnest(%s::int[], %s::float8[]) as t(w, s)
                       on conflict (user_id, bucket, window_secs, window_start)
                       do update set count = public.rate_limit_counters.count + 1
                       returning window_secs, count""",
                    (user_id, bucket, [w for _, w in lim], starts)).fetchall()
        except Exception as e:                               # noqa: BLE001 — fail open
            log.warning("rate limiter unavailable (%s); allowing", type(e).__name__)
            return Decision(True, bucket)
        counts = {r["window_secs"] if isinstance(r, dict) else r[0]: r["count"] if isinstance(r, dict) else r[1]
                  for r in rows}
        worst: Decision | None = None
        best_remaining: Decision | None = None
        for (n, w), s in zip(lim, starts):
            used = counts.get(w, 0)
            if used > n:
                retry = max(1, int(math.ceil(s + w - now)))
                if worst is None or retry > worst.retry_after_s:
                    worst = Decision(False, bucket, n, w, 0, retry)
            elif best_remaining is None or n - used < (best_remaining.remaining or 0):
                best_remaining = Decision(True, bucket, n, w, n - used)
        if worst is not None:
            obs.event(log, "rate_limited", logging.INFO, bucket=bucket, limit=worst.limit, window_s=worst.window_s,
                      retry_after_s=worst.retry_after_s)
            return worst
        return best_remaining or Decision(True, bucket)


def enforce(rt, user_id: Any, bucket: str | None) -> JSONResponse | None:
    """For routes: None = go ahead, else the 429 response to return. Uses services['rate_limiter'] (set by
    build_runtime; a services dict with rate_limiter=None — evals — disables limiting)."""
    if bucket is None or not enabled():
        return None
    limiter = (getattr(rt, "services", None) or {}).get("rate_limiter")
    if limiter is None:
        return None
    d = limiter.check(user_id, bucket)
    return None if d.allowed else d.response()


def check_decision(rt, user_id: Any, bucket: str) -> Decision:
    """Same as `enforce` but returns the Decision (voice WS, which cannot return an HTTP response)."""
    if not enabled():
        return Decision(True, bucket)
    limiter = (getattr(rt, "services", None) or {}).get("rate_limiter")
    return Decision(True, bucket) if limiter is None else limiter.check(user_id, bucket)
