"""Durable AI tasks (ARCHITECTURE-v3.1 §5): tasks, checkpointed steps and the ordered event log behind SSE replay.

Rules the runner (B3) relies on:
- `claim` hands a task to one worker (`FOR UPDATE SKIP LOCKED`); an expired lease makes it claimable again.
- `start_step` returns None when the step already succeeded with the same input hash: reuse its output, never re-run.
- `checkpoint` stores a step's output and advances the task cursor in one transaction.
- `append_event` numbers events 1, 2, 3… per task without gaps, even with concurrent writers.
"""
from __future__ import annotations

from typing import Any, Literal

from app.core.errors import Conflict
from app.domain.models import TaskKind

from .base import J, Conn, Repo, inserted

TASK = ("id::text, user_id::text, kind, status, input, cursor, result, error, idempotency_key, "
        "parent_task_id::text, attempts, max_attempts, available_at, lease_until, locked_by, created_at, updated_at, "
        "finished_at, expires_at")
STEP = "task_id::text, step_no, name, status, input_hash, output, error, attempts, external_ref, started_at, finished_at"
EVENT = "task_id::text, seq, type, data, created_at"
OPEN = "('queued','running','waiting_user')"


class TasksRepo(Repo):
    # ---------- tasks ----------
    async def create(self, user_id: str | None, kind: TaskKind, input: dict, *, idempotency_key: str | None = None,
                     parent_task_id: str | None = None, max_attempts: int = 3, ttl_hours: int = 24,
                     conn: Conn | None = None) -> dict:
        """Create a queued task. The same idempotency key returns the existing task (`created` = False)."""
        row = inserted(await self.one(
            f"insert into ai_tasks (user_id, kind, input, idempotency_key, parent_task_id, max_attempts, expires_at) "
            f"values (%s, %s, %s, %s, %s, %s, now() + make_interval(hours => %s)) "
            f"on conflict (idempotency_key) where idempotency_key is not null "
            f"do update set updated_at = ai_tasks.updated_at returning {TASK}, (xmax = 0) as created",
            (user_id, kind, J(input), idempotency_key, parent_task_id, max_attempts, ttl_hours), conn=conn))
        if not row["created"] and (row["user_id"] != user_id or row["kind"] != kind):
            raise Conflict("This idempotency key belongs to another request.", code="idempotency_conflict")
        return row

    async def get(self, task_id: str, *, user_id: str | None = None, conn: Conn | None = None) -> dict | None:
        if user_id is None:
            return await self.one(f"select {TASK} from ai_tasks where id=%s", (task_id,), conn=conn)
        return await self.one(f"select {TASK} from ai_tasks where id=%s and user_id=%s", (task_id, user_id), conn=conn)

    async def active_for_user(self, user_id: str, limit: int = 20) -> list[dict]:
        """In-flight or resumable work for GET /api/tasks/active (failed tasks can be resumed until they expire)."""
        return await self.all(
            f"select {TASK} from ai_tasks where user_id=%s and expires_at > now() "
            f"and status in ('queued','running','waiting_user','failed') order by updated_at desc limit %s",
            (user_id, limit))

    async def claim(self, worker_id: str, *, limit: int = 1, lease_seconds: int = 120,
                    kinds: list[str] | None = None) -> list[dict]:
        """Lease queued tasks (or running ones whose lease expired) to this worker; safe across instances."""
        return await self.all(
            f"update ai_tasks t set status='running', attempts=t.attempts+1, locked_by=%(w)s, "
            f"  lease_until=now() + make_interval(secs => %(lease)s), updated_at=now() "
            f"where t.id in (select id from ai_tasks "
            f"  where available_at <= now() and expires_at > now() and attempts < max_attempts "
            f"    and (status='queued' or (status='running' and lease_until < now())) "
            f"    and (%(kinds)s::text[] is null or kind = any(%(kinds)s::text[])) "
            f"  order by available_at limit %(n)s for update skip locked) returning {TASK}",
            {"w": worker_id, "lease": lease_seconds, "kinds": kinds, "n": limit})

    async def heartbeat(self, task_id: str, worker_id: str, *, lease_seconds: int = 120) -> bool:
        return await self.exec(
            "update ai_tasks set lease_until = now() + make_interval(secs => %s), updated_at=now() "
            "where id=%s and locked_by=%s and status='running'", (lease_seconds, task_id, worker_id)) > 0

    async def fail_exhausted(self) -> list[dict]:
        """Running tasks whose lease expired after their last attempt: mark failed so they surface for resume."""
        return await self.all(
            f"update ai_tasks set status='failed', finished_at=now(), lease_until=null, locked_by=null, "
            f"updated_at=now(), error=coalesce(error, '{{\"code\": \"lease_expired\"}}'::jsonb) "
            f"where status='running' and lease_until < now() and attempts >= max_attempts returning {TASK}")

    async def wait_for_user(self, task_id: str, *, conn: Conn | None = None) -> dict | None:
        return await self.one(
            f"update ai_tasks set status='waiting_user', lease_until=null, locked_by=null, updated_at=now() "
            f"where id=%s and status in ('queued','running') returning {TASK}", (task_id,), conn=conn)

    async def complete(self, task_id: str, result: dict, *,
                       status: Literal["succeeded", "partially_succeeded"] = "succeeded",
                       conn: Conn | None = None) -> dict | None:
        return await self.one(
            f"update ai_tasks set status=%s, result=%s, error=null, finished_at=now(), lease_until=null, "
            f"locked_by=null, updated_at=now() where id=%s and status in {OPEN} returning {TASK}",
            (status, J(result), task_id), conn=conn)

    async def fail(self, task_id: str, error: dict, *, retry_in_seconds: float | None = None,
                   conn: Conn | None = None) -> dict | None:
        """Retry later (back to queued) while attempts remain and a delay is given; otherwise mark failed."""
        return await self.one(
            f"update ai_tasks set "
            f"  status = case when %(r)s::float8 is not null and attempts < max_attempts then 'queued' else 'failed' end, "
            f"  available_at = case when %(r)s::float8 is not null and attempts < max_attempts "
            f"    then now() + make_interval(secs => %(r)s::float8) else available_at end, "
            f"  finished_at = case when %(r)s::float8 is not null and attempts < max_attempts then null else now() end, "
            f"  error=%(e)s, lease_until=null, locked_by=null, updated_at=now() "
            f"where id=%(id)s and status in {OPEN} returning {TASK}",
            {"r": retry_in_seconds, "e": J(error), "id": task_id}, conn=conn)

    async def cancel(self, task_id: str, user_id: str) -> bool:
        return await self.exec(
            f"update ai_tasks set status='cancelled', finished_at=now(), lease_until=null, locked_by=null, "
            f"updated_at=now() where id=%s and user_id=%s and status in ('queued','running','waiting_user','failed')",
            (task_id, user_id)) > 0

    async def resume(self, task_id: str, user_id: str, *, input_patch: dict | None = None) -> dict | None:
        """Re-queue a task waiting for the user or failed; succeeded steps are kept and skipped by the runner."""
        return await self.one(
            f"update ai_tasks set status='queued', available_at=now(), error=null, finished_at=null, "
            f"  max_attempts=greatest(max_attempts, attempts + 1), input = input || %s, updated_at=now() "
            f"where id=%s and user_id=%s and status in ('waiting_user','failed') and expires_at > now() "
            f"returning {TASK}", (J(input_patch or {}), task_id, user_id))

    # ---------- steps ----------
    async def steps(self, task_id: str) -> list[dict]:
        return await self.all(f"select {STEP} from ai_task_steps where task_id=%s order by step_no", (task_id,))

    async def get_step(self, task_id: str, step_no: int, *, conn: Conn | None = None) -> dict | None:
        return await self.one(f"select {STEP} from ai_task_steps where task_id=%s and step_no=%s",
                              (task_id, step_no), conn=conn)

    async def start_step(self, task_id: str, step_no: int, name: str, *, input_hash: str | None = None,
                         conn: Conn | None = None) -> dict | None:
        """Mark a step running. None = it already succeeded with this input: reuse `get_step(...)['output']`."""
        return await self.one(
            f"insert into ai_task_steps (task_id, step_no, user_id, name, status, input_hash, attempts, started_at) "
            f"select t.id, %(n)s, t.user_id, %(name)s, 'running', %(h)s, 1, now() from ai_tasks t where t.id=%(t)s "
            f"on conflict (task_id, step_no) do update set status='running', name=excluded.name, "
            f"  input_hash=excluded.input_hash, attempts=ai_task_steps.attempts+1, started_at=now(), "
            f"  finished_at=null, error=null "
            f"where ai_task_steps.status <> 'succeeded' or ai_task_steps.input_hash is distinct from excluded.input_hash "
            f"returning {STEP}", {"t": task_id, "n": step_no, "name": name, "h": input_hash}, conn=conn)

    async def set_external_ref(self, task_id: str, step_no: int, external_ref: str, *,
                               conn: Conn | None = None) -> None:
        """Save a provider handle (Doc AI job id, Managed Agent session id) as soon as it exists, so a resumed
        step polls the same job instead of starting a new one."""
        await self.exec("update ai_task_steps set external_ref=%s where task_id=%s and step_no=%s",
                        (external_ref, task_id, step_no), conn=conn)

    async def checkpoint(self, task_id: str, step_no: int, output: Any, *,
                         status: Literal["succeeded", "skipped"] = "succeeded", external_ref: str | None = None,
                         conn: Conn | None = None) -> dict:
        async with self._use(conn, tx=True) as c:
            step = inserted(await self.one(
                f"update ai_task_steps set status=%s, output=%s, error=null, finished_at=now(), "
                f"external_ref=coalesce(%s, external_ref) where task_id=%s and step_no=%s returning {STEP}",
                (status, J(output), external_ref, task_id, step_no), conn=c))
            await self.exec("update ai_tasks set cursor=greatest(cursor, %s), updated_at=now() where id=%s",
                            (step_no + 1, task_id), conn=c)
            return step

    async def wait_step(self, task_id: str, step_no: int, output: Any, *, conn: Conn | None = None) -> dict | None:
        """A step that needs the user (e.g. menu edits): keep its draft output, do not advance the cursor."""
        return await self.one(
            f"update ai_task_steps set status='waiting_user', output=%s where task_id=%s and step_no=%s "
            f"returning {STEP}", (J(output), task_id, step_no), conn=conn)

    async def fail_step(self, task_id: str, step_no: int, error: dict, *, conn: Conn | None = None) -> dict | None:
        return await self.one(
            f"update ai_task_steps set status='failed', error=%s, finished_at=now() where task_id=%s and step_no=%s "
            f"returning {STEP}", (J(error), task_id, step_no), conn=conn)

    # ---------- events ----------
    async def append_event(self, task_id: str, type: str, data: dict | None = None, *,
                           conn: Conn | None = None) -> dict:
        """Append the next event (seq = previous + 1). Locking the task row serialises writers; the insert is a
        new statement, so under READ COMMITTED it sees the event the previous writer committed."""
        async with self._use(conn, tx=True) as c:
            owner = await self.one("select user_id from ai_tasks where id=%s for update", (task_id,), conn=c)
            if owner is None:
                raise LookupError(f"task {task_id} not found")
            return inserted(await self.one(
                f"insert into ai_task_events (task_id, user_id, seq, type, data) "
                f"select %(t)s, %(u)s, coalesce(max(seq), 0) + 1, %(type)s, %(d)s from ai_task_events "
                f"where task_id=%(t)s returning {EVENT}",
                {"t": task_id, "u": owner["user_id"], "type": type, "d": J(data or {})}, conn=c))

    async def events_since(self, task_id: str, after_seq: int = 0, *, user_id: str | None = None,
                           limit: int = 500) -> list[dict]:
        """Replay for SSE reconnects: events with seq > Last-Event-ID, in order."""
        return await self.all(
            f"select {EVENT} from ai_task_events where task_id=%(t)s and seq > %(s)s "
            f"and (%(u)s::uuid is null or user_id = %(u)s::uuid) order by seq limit %(n)s",
            {"t": task_id, "s": after_seq, "u": user_id, "n": limit})
