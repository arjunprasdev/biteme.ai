"""Outbox dispatcher (B3) — the same claim/mark pattern as v1's reminder dispatcher.

One cycle (`run_dispatch_cycle`), called by the in-process scheduler or `POST /internal/dispatch`
(trusted cron, `x-cron-secret`):
  1. due reminders -> `sent` + push outbox rows                 (services/reminders_v3.py)
  2. claim due outbox rows for kinds with a registered sender   (FOR UPDATE SKIP LOCKED, committed)
  3. send each OUTSIDE any transaction; mark sent / failed (backoff) / dead (permanent or max attempts)
  4. task housekeeping: reap_exhausted (crash on last attempt -> failed + resume card), purge_expired
  5. B9: data retention (app/services/retention.py; at most once per interval)
  6. B6: start today's nightly_resolve task (idempotent per UTC day) when the research agent is configured

Senders: `fn(conn, row) -> None`; raise PermanentSendError for errors that will never succeed.
A row stuck in 'sending' (dispatcher crashed mid-send) is reclaimed after 5 min (OutboxRepo.claim_due),
so delivery is at-least-once: senders must be idempotent (push uses the reminder id as tag/dedupe).
"""
from __future__ import annotations

import logging
from typing import Any, Callable

from app.db.conn_v3 import ConnFactory
from app.db.repos.outbox import OutboxRepo
from app.db.repos.tasks import TaskRepo
from app.services.reminders_v3 import enqueue_due_reminders

log = logging.getLogger("biteme.outbox")


class PermanentSendError(Exception):
    pass


Sender = Callable[[Any, dict], None]


def push_sender(push_client) -> Sender:
    """push_client.send(subscription_row, payload) -> None; raise an exception with `status_code` 404/410
    for a gone subscription. MERGE: wrap v1's pywebpush/VAPID sender."""
    def send(conn, row: dict) -> None:
        subs = conn.execute("select * from public.push_subscriptions where user_id = %s", (row["user_id"],)).fetchall()
        conn.commit()
        if not subs:
            return                                  # reminder stays visible in-app
        delivered, transient = 0, None
        for s in subs:
            try:
                push_client.send(s, row["payload"])
                delivered += 1
                conn.execute("update public.push_subscriptions set last_success_at = now(), failed_count = 0 where id = %s",
                             (s["id"],))
            except Exception as e:                  # noqa: BLE001
                code = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
                if code in (404, 410):
                    conn.execute("delete from public.push_subscriptions where id = %s", (s["id"],))
                else:
                    conn.execute("update public.push_subscriptions set failed_count = failed_count + 1 where id = %s",
                                 (s["id"],))
                    transient = e
            conn.commit()
        if delivered == 0 and transient is not None:
            raise transient
    return send


def habits_rebuild_sender(rebuild: Callable[[Any, Any], None]) -> Sender:
    """analytics/habits_rebuild -> v1 habit builder (MERGE: `services/habit` rebuild(conn, user_id))."""
    def send(conn, row: dict) -> None:
        p = row["payload"] or {}
        if p.get("event") != "habits_rebuild":
            return                                  # other analytics events: nothing to do yet
        with conn.transaction():
            rebuild(conn, row["user_id"])
    return send


def run_dispatch_cycle(factory: ConnFactory, senders: dict[str, Sender], *, limit: int = 50,
                       services: dict | None = None) -> dict:
    stats = {"reminders": 0, "sent": 0, "retry": 0, "dead": 0, "reaped_tasks": 0, "purged_tasks": 0}
    with factory() as c:
        stats["reminders"] = enqueue_due_reminders(c)
    with factory() as c:
        rows = OutboxRepo(c).claim_due(limit=limit, kinds=sorted(senders)) if senders else []
    with factory() as c:
        ob = OutboxRepo(c)
        for r in rows:
            try:
                senders[r["kind"]](c, r)
                c.commit()
                ob.mark_sent(r["id"])
                stats["sent"] += 1
            except PermanentSendError as e:
                c.rollback()
                ob.mark_failed(r["id"], str(e), permanent=True)
                stats["dead"] += 1
            except Exception as e:                  # noqa: BLE001
                c.rollback()
                log.warning("outbox %s (%s) failed: %s", r["id"], r["kind"], e)
                back = min(3600, 30 * 2 ** max(0, r["attempts"] - 1))
                m = ob.mark_failed(r["id"], f"{type(e).__name__}: {e}", backoff_seconds=back)
                stats["dead" if m and m["status"] == "dead" else "retry"] += 1
            c.commit()
    with factory() as c:
        t = TaskRepo(c)
        reaped = t.reap_exhausted_ids()
        for tid in reaped:
            t.append_event(tid, "task.failed", {"error": {"code": "lease_expired", "retryable": True,
                                                          "message": "The worker stopped; tap resume to continue."}})
        stats["reaped_tasks"] = len(reaped)
        stats["purged_tasks"] = t.purge_expired()
        # B5: expired Document AI extraction cache rows (30-day TTL)
        stats["purged_extract_cache"] = c.execute(
            "delete from public.menu_extract_cache where expires_at < now()").rowcount
    # B9: data retention (throttled to once per BITEME_RETENTION_INTERVAL_MINUTES per process)
    try:
        from app.services.retention import maybe_run
        stats["retention"] = maybe_run(factory)
    except Exception:                               # noqa: BLE001 — housekeeping must not break delivery
        log.exception("retention run failed")
        stats["retention"] = {"error": True}
    if services:
        # B6: one nightly_resolve system task per UTC day (research for top-N provisional dishes per region)
        from app.services.research.nightly import maybe_start
        with factory() as c:
            t = maybe_start(c, services)
            c.commit()
            stats["nightly_task"] = str(t["id"]) if t else None
    return stats
