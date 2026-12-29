"""Action Registry log + undo (006). One row per executed action, UI or voice alike."""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from app.domain.vocab import ActionChannel, ActionRisk


class ActionLogRepo:
    def __init__(self, conn):
        self.c = conn

    def record(self, *, user_id: UUID, action: str, risk: ActionRisk | str, channel: ActionChannel | str,
               args: dict[str, Any], idempotency_key: str, result: dict | None = None,
               undo_payload: dict | None = None, undo_seconds: int | None = 30,
               task_id: UUID | None = None) -> tuple[dict, bool]:
        """Insert; on a repeated (user_id, idempotency_key) return the original row and False.
        The handler must check `created` and NOT re-run side effects when it is False."""
        undoable = undo_payload is not None and undo_seconds
        row = self.c.execute(
            """insert into public.action_log (user_id, action, risk, channel, args, result, idempotency_key,
                                              undo_payload, undo_expires_at, task_id)
               values (%s, %s, %s, %s, %s, %s, %s, %s,
                       case when %s then now() + make_interval(secs => %s) end, %s)
               on conflict (user_id, idempotency_key) do nothing returning *""",
            (user_id, action, ActionRisk(risk).value, ActionChannel(channel).value, Jsonb(args),
             Jsonb(result) if result is not None else None, idempotency_key,
             Jsonb(undo_payload) if undo_payload is not None else None, bool(undoable), undo_seconds or 0,
             task_id)).fetchone()
        if row:
            return row, True
        return self.c.execute("select * from public.action_log where user_id = %s and idempotency_key = %s",
                              (user_id, idempotency_key)).fetchone(), False

    def set_result(self, action_id: UUID, result: dict, undo_payload: dict | None = None) -> None:
        self.c.execute(
            "update public.action_log set result = %s, undo_payload = coalesce(%s, undo_payload) where id = %s",
            (Jsonb(result), Jsonb(undo_payload) if undo_payload is not None else None, action_id))

    def complete(self, action_id: UUID, result: dict, *, undo_payload: dict | None = None,
                 undo_seconds: int | None = 30) -> dict:
        """B3: set the result and (for reversible writes) the undo payload + expiry, after the handler ran in
        the same transaction as `record`. The undo window starts now, not at record time."""
        undoable = undo_payload is not None and bool(undo_seconds)
        return self.c.execute(
            """update public.action_log
                  set result = %s, undo_payload = %s,
                      undo_expires_at = case when %s then now() + make_interval(secs => %s) end
                where id = %s returning *""",
            (Jsonb(result), Jsonb(undo_payload) if undoable else None, undoable, undo_seconds or 0,
             action_id)).fetchone()

    def get(self, action_id: UUID, user_id: UUID) -> dict | None:
        return self.c.execute("select * from public.action_log where id = %s and user_id = %s",
                              (action_id, user_id)).fetchone()

    def last_undoable(self, user_id: UUID) -> dict | None:
        """For voice 'undo that': newest action that can still be undone."""
        return self.c.execute(
            """select * from public.action_log
                where user_id = %s and undo_payload is not null and undone_at is null and undo_expires_at > now()
                order by created_at desc limit 1""", (user_id,)).fetchone()

    def claim_undo(self, action_id: UUID, user_id: UUID) -> dict | None:
        """Atomically mark undone. None = not found, already undone, expired or not undoable.
        Caller applies undo_payload in the SAME transaction."""
        return self.c.execute(
            """update public.action_log set undone_at = now()
                where id = %s and user_id = %s and undo_payload is not null and undone_at is null
                  and undo_expires_at > now()
            returning *""", (action_id, user_id)).fetchone()

    def recent(self, user_id: UUID, since: datetime | None = None, limit: int = 50) -> list[dict]:
        return self.c.execute(
            """select * from public.action_log where user_id = %s and (%s::timestamptz is null or created_at >= %s)
                order by created_at desc limit %s""", (user_id, since, since, limit)).fetchall()
