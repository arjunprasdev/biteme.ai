"""Three memory tiers (006): working (conversation_state), episodic (interaction_log), semantic (user_memory)."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from app.domain.vocab import ConversationChannel, InteractionRole, MemoryKind


class MemoryRepo:
    def __init__(self, conn):
        self.c = conn

    # ---- working memory ----
    def get_or_create_conversation(self, user_id: UUID, channel: ConversationChannel | str,
                                   language: str = "en-IN", ttl_hours: int = 24) -> dict:
        """Newest unexpired conversation for (user, channel), else a fresh one. Voice and text are
        separate threads but share semantic memory."""
        ch = ConversationChannel(channel).value
        row = self.c.execute(
            """select * from public.conversation_state
                where user_id = %s and channel = %s and expires_at > now()
                order by last_turn_at desc limit 1""", (user_id, ch)).fetchone()
        if row:
            return row
        return self.c.execute(
            """insert into public.conversation_state (user_id, channel, language, expires_at)
               values (%s, %s, %s, now() + make_interval(hours => %s)) returning *""",
            (user_id, ch, language, ttl_hours)).fetchone()

    def update_working(self, conversation_id: UUID, user_id: UUID, *, patch: dict[str, Any] | None = None,
                       summary: str | None = None, language: str | None = None, ttl_hours: int = 24) -> dict | None:
        """Shallow-merge `patch` into working (top-level keys replaced; a key set to None is removed),
        bump turn_count and slide the expiry."""
        patch = patch or {}
        removes = [k for k, v in patch.items() if v is None]
        sets = {k: v for k, v in patch.items() if v is not None}
        return self.c.execute(
            """update public.conversation_state
                  set working = (working || %s) - %s::text[], summary = coalesce(%s, summary),
                      language = coalesce(%s, language), turn_count = turn_count + 1,
                      last_turn_at = now(), expires_at = now() + make_interval(hours => %s)
                where id = %s and user_id = %s returning *""",
            (Jsonb(sets), removes, summary, language, ttl_hours, conversation_id, user_id)).fetchone()

    # ---- episodic ----
    def log_interaction(self, user_id: UUID, role: InteractionRole | str, kind: str, content: dict[str, Any], *,
                        conversation_id: UUID | None = None, task_id: UUID | None = None) -> dict:
        return self.c.execute(
            """insert into public.interaction_log (user_id, conversation_id, task_id, role, kind, content)
               values (%s, %s, %s, %s, %s, %s) returning *""",
            (user_id, conversation_id, task_id, InteractionRole(role).value, kind, Jsonb(content))).fetchone()

    def recent_interactions(self, conversation_id: UUID, limit: int = 20) -> list[dict]:
        rows = self.c.execute(
            "select * from public.interaction_log where conversation_id = %s order by id desc limit %s",
            (conversation_id, limit)).fetchall()
        return rows[::-1]

    # ---- semantic ----
    def list_facts(self, user_id: UUID, kind: MemoryKind | str | None = None) -> list[dict]:
        return self.c.execute(
            """select * from public.user_memory where user_id = %s and status = 'active'
                 and (%s::text is null or kind = %s) order by updated_at desc""",
            (user_id, kind and MemoryKind(kind).value, kind and MemoryKind(kind).value)).fetchall()

    def get_fact(self, memory_id: UUID, user_id: UUID) -> dict | None:
        return self.c.execute("select * from public.user_memory where id = %s and user_id = %s",
                              (memory_id, user_id)).fetchone()

    def upsert_fact(self, user_id: UUID, *, kind: MemoryKind | str, fact_key: str, text: str,
                    value: dict | None = None, confidence: float = 1.0, source: str = "ui",
                    evidence_ids: list[UUID] | None = None) -> tuple[dict, dict | None]:
        """One active fact per (user, fact_key). The previous active fact is retired ('deleted') and
        returned so the action can store it as undo payload. A user-rejected inferred fact is never
        re-asserted by inference (returns the rejected row unchanged, previous=None)."""
        k = MemoryKind(kind).value
        if k == "inferred":
            rejected = self.c.execute(
                """select * from public.user_memory where user_id = %s and fact_key = %s and status = 'rejected'
                    order by updated_at desc limit 1""", (user_id, fact_key)).fetchone()
            if rejected:
                return rejected, None
        prev = self.c.execute(
            """update public.user_memory set status = 'deleted', updated_at = now()
                where user_id = %s and fact_key = %s and status = 'active' returning *""",
            (user_id, fact_key)).fetchone()
        new = self.c.execute(
            """insert into public.user_memory (user_id, kind, fact_key, value, text, confidence, source, evidence_ids)
               values (%s, %s, %s, %s, %s, %s, %s, %s) returning *""",
            (user_id, k, fact_key, Jsonb(value or {}), text, confidence, source, evidence_ids or [])).fetchone()
        return new, prev

    def set_fact_status(self, memory_id: UUID, user_id: UUID, status: str) -> dict | None:
        """'deleted' (forget), 'rejected' (user says an inferred fact is wrong), or 'active' (undo).
        Re-activating fails (returns None) if another fact with the same key is active."""
        if status not in ("active", "rejected", "deleted"):
            raise ValueError(status)
        if status == "active":
            return self.c.execute(
                """update public.user_memory m set status = 'active', updated_at = now()
                    where id = %s and user_id = %s
                      and not exists (select 1 from public.user_memory o where o.user_id = m.user_id
                                      and o.fact_key = m.fact_key and o.status = 'active' and o.id <> m.id)
                returning *""", (memory_id, user_id)).fetchone()
        return self.c.execute(
            "update public.user_memory set status = %s, updated_at = now() where id = %s and user_id = %s returning *",
            (status, memory_id, user_id)).fetchone()
