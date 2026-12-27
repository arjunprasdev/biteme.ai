from __future__ import annotations

from datetime import datetime

from .base import J, Repo

COLS = ("id::text, user_id::text, kind, reco_session_id::text, due_at, expires_at, status, attempts, channel, "
        "payload, sent_at, answered_at")


class RemindersRepo(Repo):
    async def create(self, user_id: str, *, kind: str, reco_session_id: str | None, due_at: datetime,
                     expires_at: datetime, payload: dict) -> dict:
        return await self.one(  # type: ignore[return-value]
            f"insert into reminders (user_id, kind, reco_session_id, due_at, expires_at, payload) "
            f"values (%s,%s,%s,%s,%s,%s) returning {COLS}",
            (user_id, kind, reco_session_id, due_at, expires_at, J(payload)))

    async def claim_due(self, now: datetime, limit: int = 50) -> list[dict]:
        """Atomically claim due reminders. SKIP LOCKED makes this safe with >1 API instance or an external cron."""
        return await self.all(
            f"update reminders set status='sending', attempts=attempts+1 where id in ("
            f"  select id from reminders where status='scheduled' and due_at <= %s and expires_at > %s "
            f"  order by due_at limit %s for update skip locked) returning {COLS}", (now, now, limit))

    async def release_stuck(self, older_than: datetime) -> int:
        """Reminders left in 'sending' by a crashed worker go back to the queue (max 3 attempts)."""
        return await self.exec("update reminders set status = case when attempts >= 3 then 'failed' else 'scheduled' end "
                               "where status='sending' and due_at < %s", (older_than,))

    async def mark_sent(self, rid: str, channel: str, error: str | None = None) -> None:
        await self.exec("update reminders set status='sent', sent_at=now(), channel=%s, last_error=%s where id=%s and status='sending'",
                        (channel, error, rid))

    async def mark_failed(self, rid: str, error: str) -> None:
        await self.exec("update reminders set status = case when attempts >= 3 then 'failed' else 'scheduled' end, "
                        "due_at = now() + interval '5 minutes', last_error=%s where id=%s", (error, rid))

    async def expire(self, now: datetime) -> list[dict]:
        return await self.all("update reminders set status='expired' where status in ('scheduled','sent') "
                              "and expires_at <= %s returning id::text, user_id::text, kind", (now,))

    async def get(self, user_id: str, rid: str) -> dict | None:
        return await self.one(f"select {COLS} from reminders where id=%s and user_id=%s", (rid, user_id))

    async def pending_for_user(self, user_id: str, now: datetime) -> list[dict]:
        """What the in-app inbox shows: already-sent (or due) and not yet answered."""
        return await self.all(f"select {COLS} from reminders where user_id=%s and expires_at > %s and "
                              f"(status='sent' or (status='scheduled' and due_at <= %s)) order by due_at desc",
                              (user_id, now, now))

    async def upcoming_for_user(self, user_id: str, now: datetime) -> list[dict]:
        return await self.all(f"select {COLS} from reminders where user_id=%s and status='scheduled' and due_at > %s "
                              f"order by due_at", (user_id, now))

    async def set_status(self, user_id: str, rid: str, status: str) -> bool:
        extra = ", answered_at=now()" if status in ("answered", "dismissed") else ""
        return await self.exec(f"update reminders set status=%s{extra} where id=%s and user_id=%s "
                               f"and status in ('scheduled','sending','sent')", (status, rid, user_id)) > 0

    async def cancel_open_followups(self, user_id: str, *, created_after: datetime) -> int:
        """User logged a meal on their own -> pending follow-ups created recently are no longer needed."""
        return await self.exec("update reminders set status='cancelled' where user_id=%s and kind='meal_followup' "
                               "and status in ('scheduled') and not (payload ? 'chosen_id') and created_at >= %s", (user_id, created_after))

    async def reschedule(self, user_id: str, rid: str, due_at: datetime) -> None:
        await self.exec("update reminders set due_at=%s where id=%s and user_id=%s and status='scheduled'",
                        (due_at, rid, user_id))

    async def choose(self, user_id: str, rid: str, item_id: str) -> bool:
        # The join enforces both ownership and membership in this recommendation.
        return await self.exec(
            "update reminders r set payload = r.payload || jsonb_build_object('chosen_id', i.id::text, "
            "'chosen_name', i.name) from reco_items i where r.user_id=%s and r.id=%s and i.id=%s "
            "and i.session_id=r.reco_session_id and i.user_id=r.user_id and r.expires_at>now() "
            "and r.status in ('scheduled','sending','sent')", (user_id, rid, item_id)) > 0
