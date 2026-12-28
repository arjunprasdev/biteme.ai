"""Shared memory service storage (ARCHITECTURE-v3.1 §2.5): working memory (conversation_state, resumable 24 h),
episodic interaction log, and semantic user memory.

Write-policy invariants enforced in SQL:
- A stated fact (user said it) always wins; an inferred fact never overwrites an active stated one.
- An inferred fact is never re-created for a key the user rejected or deleted.
- Deleting a memory erases its text and value; only the key stays, so the inference stays suppressed."""
from __future__ import annotations

from app.domain.models import ConversationChannel, InteractionRole, MemoryKind

from .base import J, Conn, Repo

CONV = "id::text, user_id::text, channel, language, working, summary, turn_count, last_turn_at, expires_at, created_at"
INTER = "id, user_id::text, conversation_id::text, task_id::text, role, kind, content, created_at"
MEM = ("id::text, user_id::text, kind, fact_key, value, text, confidence, source, evidence_ids::text[] as evidence_ids, "
       "status, created_at, updated_at")


class MemoryRepo(Repo):
    # ---------- working memory ----------
    async def open_conversation(self, user_id: str, channel: ConversationChannel, *, language: str = "en-IN",
                                ttl_hours: int = 24) -> dict:
        return await self.one(  # type: ignore[return-value]
            f"insert into conversation_state (user_id, channel, language, expires_at) "
            f"values (%s, %s, %s, now() + make_interval(hours => %s)) returning {CONV}",
            (user_id, channel, language, ttl_hours))

    async def current_conversation(self, user_id: str, channel: ConversationChannel) -> dict | None:
        return await self.one(
            f"select {CONV} from conversation_state where user_id=%s and channel=%s and expires_at > now() "
            f"order by last_turn_at desc limit 1", (user_id, channel))

    async def get_conversation(self, user_id: str, conversation_id: str) -> dict | None:
        return await self.one(f"select {CONV} from conversation_state where id=%s and user_id=%s and expires_at > now()",
                              (conversation_id, user_id))

    async def save_turn(self, user_id: str, conversation_id: str, working: dict, *, summary: str | None = None,
                        language: str | None = None, ttl_hours: int = 24, conn: Conn | None = None) -> dict | None:
        """Store working memory after a turn and extend the 24 h resume window. None = conversation expired."""
        return await self.one(
            f"update conversation_state set working=%s, summary=coalesce(%s, summary), "
            f"language=coalesce(%s, language), turn_count=turn_count+1, last_turn_at=now(), "
            f"expires_at=now() + make_interval(hours => %s) "
            f"where id=%s and user_id=%s and expires_at > now() returning {CONV}",
            (J(working), summary, language, ttl_hours, conversation_id, user_id), conn=conn)

    async def end_conversation(self, user_id: str, conversation_id: str) -> bool:
        return await self.exec("update conversation_state set expires_at=now() where id=%s and user_id=%s",
                               (conversation_id, user_id)) > 0

    # ---------- episodic ----------
    async def log_interaction(self, user_id: str, role: InteractionRole, kind: str, content: dict, *,
                              conversation_id: str | None = None, task_id: str | None = None,
                              conn: Conn | None = None) -> int:
        row = await self.one(
            "insert into interaction_log (user_id, conversation_id, task_id, role, kind, content) "
            "values (%s, %s, %s, %s, %s, %s) returning id",
            (user_id, conversation_id, task_id, role, kind, J(content)), conn=conn)
        return row["id"]  # type: ignore[index]

    async def interactions(self, user_id: str, *, conversation_id: str | None = None, limit: int = 50) -> list[dict]:
        """The latest `limit` entries, oldest first."""
        rows = await self.all(
            f"select {INTER} from interaction_log where user_id=%(u)s "
            f"and (%(c)s::uuid is null or conversation_id = %(c)s::uuid) order by id desc limit %(n)s",
            {"u": user_id, "c": conversation_id, "n": limit})
        return rows[::-1]

    # ---------- semantic ----------
    async def list_memory(self, user_id: str, *, include_rejected: bool = False) -> list[dict]:
        statuses = ["active", "rejected"] if include_rejected else ["active"]
        return await self.all(f"select {MEM} from user_memory where user_id=%s and status = any(%s) "
                              f"order by updated_at desc", (user_id, statuses))

    async def remember(self, user_id: str, *, fact_key: str, text: str, source: str, kind: MemoryKind = "stated",
                       value: dict | None = None, confidence: float = 1.0, evidence_ids: list[str] | None = None,
                       conn: Conn | None = None) -> dict | None:
        """Upsert the active fact for `fact_key`. None = suppressed by the write policy (see module doc)."""
        return await self.one(
            f"insert into user_memory (user_id, kind, fact_key, value, text, confidence, source, evidence_ids) "
            f"select %(u)s, %(kind)s, %(k)s, %(v)s, %(t)s, %(c)s, %(s)s, %(ev)s::uuid[] "
            f"where %(kind)s = 'stated' or not exists (select 1 from user_memory where user_id=%(u)s "
            f"  and fact_key=%(k)s and status in ('rejected','deleted')) "
            f"on conflict (user_id, fact_key) where status = 'active' do update set kind=excluded.kind, "
            f"  value=excluded.value, text=excluded.text, confidence=excluded.confidence, source=excluded.source, "
            f"  evidence_ids=excluded.evidence_ids, updated_at=now() "
            f"where user_memory.kind = 'inferred' or excluded.kind = 'stated' returning {MEM}",
            {"u": user_id, "kind": kind, "k": fact_key, "v": J(value or {}), "t": text, "c": confidence, "s": source,
             "ev": evidence_ids or []}, conn=conn)

    async def correct_memory(self, user_id: str, memory_id: str, *, text: str, value: dict | None = None) -> dict | None:
        """A user edit makes the fact stated (confidence 1)."""
        return await self.one(
            f"update user_memory set text=%s, value=coalesce(%s, value), kind='stated', confidence=1.0, source='ui', "
            f"updated_at=now() where id=%s and user_id=%s and status='active' returning {MEM}",
            (text, J(value) if value is not None else None, memory_id, user_id))

    async def reject_memory(self, user_id: str, memory_id: str) -> bool:
        return await self.exec("update user_memory set status='rejected', updated_at=now() "
                               "where id=%s and user_id=%s and status='active'", (memory_id, user_id)) > 0

    async def delete_memory(self, user_id: str, memory_id: str) -> bool:
        return await self.exec(
            "update user_memory set status='deleted', text='', value='{}', evidence_ids='{}', updated_at=now() "
            "where id=%s and user_id=%s and status in ('active','rejected')", (memory_id, user_id)) > 0
