"""Action Registry log (ARCHITECTURE-v3.1 §2.3, §6.3): one row per executed action, keyed by the client's
idempotency key, holding the inverse operation that Undo runs.

Policy enforced here: a `reversible_write` must carry an inverse (Undo for `undo_window_seconds`, default 10 s);
a `confirm_write` (irreversible deletion only) never does."""
from __future__ import annotations

from app.domain.models import ActionChannel, ActionRisk

from .base import J, Conn, Repo

COLS = ("id::text, user_id::text, action, risk, channel, args, result, idempotency_key, undo_payload, "
        "undo_expires_at, undone_at, task_id::text, created_at")
UNDO_WINDOW_SECONDS = 10


class ActionLogRepo(Repo):
    async def record(self, user_id: str, action: str, *, risk: ActionRisk, channel: ActionChannel, args: dict,
                     idempotency_key: str, result: dict | None = None, undo_payload: dict | None = None,
                     undo_window_seconds: int = UNDO_WINDOW_SECONDS, task_id: str | None = None,
                     conn: Conn | None = None) -> dict | None:
        """Insert the log row (call it inside the action's own transaction). None = this idempotency key was
        already used: roll back and return `by_key(...)['result']` instead of acting twice."""
        if risk == "reversible_write" and undo_payload is None:
            raise ValueError(f"{action}: a reversible_write needs an undo_payload")
        if risk == "confirm_write" and undo_payload is not None:
            raise ValueError(f"{action}: confirm_write is irreversible and cannot carry an undo_payload")
        return await self.one(
            f"insert into action_log (user_id, action, risk, channel, args, result, idempotency_key, undo_payload, "
            f"  undo_expires_at, task_id) values (%(u)s, %(a)s, %(risk)s, %(ch)s, %(args)s, %(res)s, %(key)s, "
            f"  %(undo)s, case when %(undo)s::jsonb is null then null "
            f"    else now() + make_interval(secs => %(win)s) end, %(task)s) "
            f"on conflict (user_id, idempotency_key) do nothing returning {COLS}",
            {"u": user_id, "a": action, "risk": risk, "ch": channel, "args": J(args),
             "res": J(result) if result is not None else None, "key": idempotency_key,
             "undo": J(undo_payload) if undo_payload is not None else None, "win": undo_window_seconds,
             "task": task_id}, conn=conn)

    async def set_result(self, user_id: str, action_id: str, result: dict, *, conn: Conn | None = None) -> None:
        await self.exec("update action_log set result=%s where id=%s and user_id=%s",
                        (J(result), action_id, user_id), conn=conn)

    async def by_key(self, user_id: str, idempotency_key: str) -> dict | None:
        return await self.one(f"select {COLS} from action_log where user_id=%s and idempotency_key=%s",
                              (user_id, idempotency_key))

    async def get(self, user_id: str, action_id: str) -> dict | None:
        return await self.one(f"select {COLS} from action_log where id=%s and user_id=%s", (action_id, user_id))

    async def claim_undo(self, user_id: str, action_id: str | None = None, *, conn: Conn | None = None) -> dict | None:
        """Atomically mark an action undone and return it (with its undo_payload) so the caller runs the inverse
        in the same transaction. `action_id=None` picks the latest undoable action ("undo that"). None = nothing
        undoable: already undone, window expired, or not reversible."""
        return await self.one(
            f"update action_log set undone_at=now() where id = (select id from action_log "
            f"  where user_id=%(u)s and undo_payload is not null and undone_at is null and undo_expires_at > now() "
            f"    and (%(id)s::uuid is null or id = %(id)s::uuid) "
            f"  order by created_at desc limit 1 for update) returning {COLS}",
            {"u": user_id, "id": action_id}, conn=conn)

    async def recent(self, user_id: str, limit: int = 20) -> list[dict]:
        return await self.all(f"select {COLS} from action_log where user_id=%s order by created_at desc limit %s",
                              (user_id, limit))
