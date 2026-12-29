"""Follow-up planning + due-reminder dispatch through the outbox (B3).

v1 behaviour kept (ARCHITECTURE §reminders): follow-up due 120 min after the choice/recommendation
(`FOLLOWUP_DELAY_MIN`), shifted to the end of quiet hours (profile tz), expires 18 h after due
(`FOLLOWUP_EXPIRES_HOURS`). `scheduled -> sent` makes it visible in-app; Web Push is now an outbox row.

MERGE: v1 `services/reminders/planner.py` and `dispatcher.py` own these rules; replace `plan_due` with the
v1 planner and make the v1 dispatcher call `enqueue_due_reminders` instead of sending push inline.
The chosen dish is stored at `reminders.payload.chosen` — align the key with v1's choice field.
"""
from __future__ import annotations

import os
from datetime import datetime, time, timedelta
from uuid import UUID

from psycopg.types.json import Jsonb

from app.db.repos.outbox import OutboxRepo
from app.services.intake_v3 import user_tz

FOLLOWUP_DELAY_MIN = int(os.environ.get("FOLLOWUP_DELAY_MIN", "120"))
FOLLOWUP_EXPIRES_HOURS = int(os.environ.get("FOLLOWUP_EXPIRES_HOURS", "18"))


def _in_quiet(t: time, start: time, end: time) -> bool:
    return (start <= t < end) if start <= end else (t >= start or t < end)


def plan_due(conn, user_id: UUID, base: datetime | None = None) -> tuple[datetime, datetime]:
    p = conn.execute("select quiet_start, quiet_end from public.profiles where user_id = %s", (user_id,)).fetchone()
    tz = user_tz(conn, user_id)
    due = (base or datetime.now(tz)).astimezone(tz) + timedelta(minutes=FOLLOWUP_DELAY_MIN)
    if p and _in_quiet(due.timetz().replace(tzinfo=None), p["quiet_start"], p["quiet_end"]):
        end = datetime.combine(due.date(), p["quiet_end"], tz)
        if end <= due:
            end += timedelta(days=1)
        due = end
    return due, due + timedelta(hours=FOLLOWUP_EXPIRES_HOURS)


def schedule_followup(conn, user_id: UUID, reco_session_id: UUID, *, chosen: dict | None = None,
                      slot: str | None = None) -> tuple[dict, bool]:
    """Idempotent per reco session: returns (reminder, created)."""
    existing = conn.execute(
        """select * from public.reminders where user_id = %s and reco_session_id = %s and kind = 'meal_followup'
              and status in ('scheduled','sending','sent') order by created_at desc limit 1 for update""",
        (user_id, reco_session_id)).fetchone()
    if existing:
        return existing, False
    due, exp = plan_due(conn, user_id)
    payload = {"slot": slot}
    if chosen:
        payload["chosen"] = chosen
    r = conn.execute(
        """insert into public.reminders (user_id, kind, reco_session_id, due_at, expires_at, status, payload)
           values (%s, 'meal_followup', %s, %s, %s, 'scheduled', %s) returning *""",
        (user_id, reco_session_id, due, exp, Jsonb(payload))).fetchone()
    return r, True


def enqueue_due_reminders(conn, limit: int = 100) -> int:
    """scheduled & due -> sent (visible in-app) + one push outbox row per reminder (dedupe by reminder id).
    Expired ones -> expired. One transaction; SKIP LOCKED so parallel dispatchers don't collide."""
    conn.execute("""update public.reminders set status = 'expired'
                     where status in ('scheduled','sent') and expires_at < now()""")
    rows = conn.execute(
        """with due as (select id from public.reminders where status = 'scheduled' and due_at <= now()
                         order by due_at limit %s for update skip locked)
           update public.reminders r set status = 'sent', sent_at = now(), attempts = r.attempts + 1,
                  channel = case when exists (select 1 from public.push_subscriptions s where s.user_id = r.user_id)
                                 then 'push' else 'in_app' end
             from due where r.id = due.id returning r.*""", (limit,)).fetchall()
    ob = OutboxRepo(conn)
    for r in rows:
        if r["channel"] == "push":
            chosen = (r["payload"] or {}).get("chosen") or {}
            body = f"Did you have {chosen['name']}?" if chosen.get("name") else "What did you have? Tap to log it."
            ob.enqueue("push", {"title": "Quick check-in", "body": body, "url": f"/today?log={r['id']}",
                                "tag": f"reminder-{r['id']}"},
                       user_id=r["user_id"], dedupe_key=f"push:reminder:{r['id']}")
    return len(rows)
