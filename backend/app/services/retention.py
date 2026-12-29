"""Data-retention jobs (B9). Run from the outbox dispatch cycle at most once per
BITEME_RETENTION_INTERVAL_MINUTES (default 60) per process, or on demand: `python -m app.services.retention`.

What is deleted (batched, `BITEME_RETENTION_BATCH` rows per statement, so no long locks):
  conversation_state  expired more than BITEME_RETAIN_CONVERSATION_GRACE_HOURS (1) ago. Working memory only;
                      interaction_log rows keep their content (conversation_id → NULL by the 006 FK).
  ai_task_events      older than BITEME_RETAIN_TASK_EVENTS_DAYS (7) for tasks that are finished or expired.
                      (Finished tasks are already deleted 24 h after finishing by TaskRepo.purge_expired; this
                      catches long-lived/abandoned tasks, e.g. waiting_user turns nobody resumed.)
  ai_tasks            expired `waiting_user` tasks older than BITEME_RETAIN_TASK_EVENTS_DAYS → `cancelled`
                      (they are no longer shown as resume cards; purge_expired then removes them).
  reco_sessions       Home-picks precompute sessions (input.origin = 'home_picks') older than
                      BITEME_RETAIN_PICKS_SESSIONS_DAYS (14) that nothing references (no meal log, reminder,
                      scan or current home_picks_cache row). Ordinary recommendation history is never touched.
  rate_limit_counters windows that ended more than 1 day ago.
  ai_usage            older than BITEME_RETAIN_USAGE_DAYS (90).
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

from app.core import obs

log = logging.getLogger("biteme.retention")
_last_run = 0.0
_lock = threading.Lock()


def _i(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def policy() -> dict[str, int]:
    return {"conversation_grace_hours": _i("BITEME_RETAIN_CONVERSATION_GRACE_HOURS", 1),
            "task_events_days": _i("BITEME_RETAIN_TASK_EVENTS_DAYS", 7),
            "picks_sessions_days": _i("BITEME_RETAIN_PICKS_SESSIONS_DAYS", 14),
            "usage_days": _i("BITEME_RETAIN_USAGE_DAYS", 90),
            "batch": max(100, _i("BITEME_RETENTION_BATCH", 5000)),
            "max_batches": max(1, _i("BITEME_RETENTION_MAX_BATCHES", 20))}


def _loop(conn, sql: str, params: dict, p: dict) -> int:
    total = 0
    for _ in range(p["max_batches"]):
        n = conn.execute(sql, {**params, "batch": p["batch"]}).rowcount
        conn.commit()
        total += n
        if n < p["batch"]:
            break
    return total


def run(conn, p: dict | None = None) -> dict[str, Any]:
    """Apply the policy now. `conn` must not be inside a caller's transaction (each batch commits)."""
    p = p or policy()
    t0 = time.perf_counter()
    out: dict[str, Any] = {}
    out["conversation_state"] = _loop(conn, """
        delete from public.conversation_state where id in (
          select id from public.conversation_state
           where expires_at < now() - make_interval(hours => %(h)s) limit %(batch)s)""",
        {"h": p["conversation_grace_hours"]}, p)
    out["abandoned_tasks"] = conn.execute("""
        update public.ai_tasks set status = 'cancelled', finished_at = now(), updated_at = now(),
               error = coalesce(error, '{"code":"expired","message":"Not resumed in time","retryable":false}'::jsonb)
         where status = 'waiting_user' and expires_at < now() - make_interval(days => %s)""",
        (p["task_events_days"],)).rowcount
    conn.commit()
    out["task_events"] = _loop(conn, """
        delete from public.ai_task_events where id in (
          select e.id from public.ai_task_events e join public.ai_tasks t on t.id = e.task_id
           where e.created_at < now() - make_interval(days => %(d)s)
             and (t.status in ('succeeded','partially_succeeded','failed','cancelled') or t.expires_at < now())
           limit %(batch)s)""", {"d": p["task_events_days"]}, p)
    out["picks_sessions"] = _loop(conn, """
        delete from public.reco_sessions where id in (
          select s.id from public.reco_sessions s
           where s.input ->> 'origin' = 'home_picks'
             and s.created_at < now() - make_interval(days => %(d)s)
             and not exists (select 1 from public.meal_logs m where m.reco_session_id = s.id)
             and not exists (select 1 from public.reminders r where r.reco_session_id = s.id)
             and not exists (select 1 from public.menu_scans ms where ms.session_id = s.id)
             and not exists (select 1 from public.meal_log_items li join public.reco_items ri on ri.id = li.reco_item_id
                              where ri.session_id = s.id)
             and not exists (select 1 from public.home_picks_cache h
                              where h.user_id = s.user_id and h.picks -> 'card' ->> 'session_id' = s.id::text)
           limit %(batch)s)""", {"d": p["picks_sessions_days"]}, p)
    out["rate_limit_windows"] = _loop(conn, """
        delete from public.rate_limit_counters where ctid = any(array(
          select ctid from public.rate_limit_counters
           where window_start + make_interval(secs => window_secs) < now() - interval '1 day' limit %(batch)s))""",
        {}, p)
    out["usage_rows"] = _loop(conn, """
        delete from public.ai_usage where id in (
          select id from public.ai_usage where created_at < now() - make_interval(days => %(d)s) limit %(batch)s)""",
        {"d": p["usage_days"]}, p)
    out["ms"] = round((time.perf_counter() - t0) * 1000, 1)
    obs.event(log, "retention.run", **out)
    return out


def interval_seconds() -> float:
    return 60.0 * float(os.environ.get("BITEME_RETENTION_INTERVAL_MINUTES", "60"))


def maybe_run(factory, *, now: float | None = None) -> dict[str, Any] | None:
    """Throttled entry point for run_dispatch_cycle (every ~15 s): at most once per interval per process.
    BITEME_RETENTION_ENABLED=0 turns it off (e.g. when a separate cron runs `python -m app.services.retention`)."""
    global _last_run
    if os.environ.get("BITEME_RETENTION_ENABLED", "1").lower() in ("0", "false", "off", "no"):
        return None
    now = time.monotonic() if now is None else now
    with _lock:
        if _last_run and now - _last_run < interval_seconds():
            return None
        _last_run = now
    with factory(autocommit=False) as c:
        return run(c)


def reset_throttle() -> None:
    global _last_run
    _last_run = 0.0


if __name__ == "__main__":                       # pragma: no cover - ops entry point
    import json

    from app.core.obs import configure_logging
    from app.db.conn_v3 import connect
    configure_logging()
    with connect() as c:
        print(json.dumps(run(c), indent=1))
