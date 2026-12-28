"""Transactional outbox (ARCHITECTURE-v3.1 §5.3): write the side effect (push, agent call, analytics…) with
`conn=` in the same transaction as the state change; a worker delivers it later, at least once.

A claimed row's `available_at` doubles as its lease: if the worker dies, `release_stuck` re-queues it."""
from __future__ import annotations

from app.domain.models import OutboxKind

from .base import J, Conn, Repo

COLS = ("id, user_id::text, task_id::text, kind, payload, dedupe_key, status, attempts, available_at, sent_at, "
        "last_error, created_at")


class OutboxRepo(Repo):
    async def enqueue(self, kind: OutboxKind, payload: dict, *, user_id: str | None = None,
                      task_id: str | None = None, dedupe_key: str | None = None, delay_seconds: float = 0,
                      conn: Conn | None = None) -> int | None:
        """Returns the new id, or None when `dedupe_key` was already enqueued."""
        row = await self.one(
            "insert into outbox (user_id, task_id, kind, payload, dedupe_key, available_at) "
            "values (%s, %s, %s, %s, %s, now() + make_interval(secs => %s)) "
            "on conflict (dedupe_key) do nothing returning id",
            (user_id, task_id, kind, J(payload), dedupe_key, delay_seconds), conn=conn)
        return row["id"] if row else None

    async def claim(self, *, limit: int = 20, lease_seconds: int = 60, kinds: list[str] | None = None) -> list[dict]:
        return await self.all(
            f"update outbox o set status='sending', attempts=o.attempts+1, "
            f"  available_at=now() + make_interval(secs => %(lease)s) "
            f"where o.id in (select id from outbox where status='pending' and available_at <= now() "
            f"  and (%(kinds)s::text[] is null or kind = any(%(kinds)s::text[])) "
            f"  order by available_at limit %(n)s for update skip locked) returning {COLS}",
            {"lease": lease_seconds, "kinds": kinds, "n": limit})

    async def mark_sent(self, outbox_id: int) -> bool:
        return await self.exec("update outbox set status='sent', sent_at=now(), last_error=null "
                               "where id=%s and status='sending'", (outbox_id,)) > 0

    async def mark_failed(self, outbox_id: int, error: str, *, retry_in_seconds: float = 60,
                          max_attempts: int = 5) -> dict | None:
        """Back to pending after `retry_in_seconds`, or `dead` once `max_attempts` deliveries failed."""
        return await self.one(
            f"update outbox set status = case when attempts >= %(max)s then 'dead' else 'pending' end, "
            f"available_at = now() + make_interval(secs => %(r)s), last_error=%(e)s "
            f"where id=%(id)s and status='sending' returning {COLS}",
            {"max": max_attempts, "r": retry_in_seconds, "e": error[:2000], "id": outbox_id})

    async def release_stuck(self) -> int:
        """Rows left in 'sending' past their lease (crashed worker) are delivered again."""
        return await self.exec("update outbox set status='pending' where status='sending' and available_at < now()")
