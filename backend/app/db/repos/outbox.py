"""Outbox (006): side effects written in the same transaction as the state change, sent later."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from app.domain.vocab import OutboxKind


class OutboxRepo:
    def __init__(self, conn, max_attempts: int = 5):
        self.c = conn
        self.max_attempts = max_attempts

    def enqueue(self, kind: OutboxKind | str, payload: dict[str, Any], *, user_id: UUID | None = None,
                task_id: UUID | None = None, dedupe_key: str | None = None, delay_seconds: int = 0) -> dict | None:
        """Returns the new row, or None when dedupe_key already exists (already enqueued)."""
        return self.c.execute(
            """insert into public.outbox (kind, payload, user_id, task_id, dedupe_key, available_at)
               values (%s, %s, %s, %s, %s, now() + make_interval(secs => %s))
               on conflict (dedupe_key) do nothing returning *""",
            (OutboxKind(kind).value, Jsonb(payload), user_id, task_id, dedupe_key, delay_seconds)).fetchone()

    def claim_due(self, limit: int = 20, kinds: list[str] | None = None) -> list[dict]:
        """pending & due -> sending. Rows stuck in 'sending' > 5 min (crashed sender) are reclaimed."""
        return self.c.execute(
            """with c as (
                 select id from public.outbox
                  where ((status = 'pending' and available_at <= now())
                         or (status = 'sending' and available_at < now() - interval '5 minutes'))
                    and (%(k)s::text[] is null or kind = any(%(k)s::text[]))
                  order by available_at limit %(n)s for update skip locked)
               update public.outbox o set status = 'sending', attempts = o.attempts + 1, available_at = now()
                 from c where o.id = c.id returning o.*""", {"k": kinds, "n": limit}).fetchall()

    def mark_sent(self, outbox_id: int) -> None:
        self.c.execute("update public.outbox set status = 'sent', sent_at = now(), last_error = null where id = %s",
                       (outbox_id,))

    def mark_failed(self, outbox_id: int, error: str, *, backoff_seconds: int = 30, permanent: bool = False) -> dict:
        """Transient -> pending with backoff; permanent or out of attempts -> dead."""
        return self.c.execute(
            """update public.outbox
                  set status = case when %(p)s or attempts >= %(max)s then 'dead' else 'pending' end,
                      available_at = now() + make_interval(secs => %(b)s), last_error = left(%(e)s, 2000)
                where id = %(id)s returning *""",
            {"p": permanent, "max": self.max_attempts, "b": backoff_seconds, "e": error, "id": outbox_id}).fetchone()
