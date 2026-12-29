"""Durable AI tasks: ai_tasks + ai_task_steps + ai_task_events (006)."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from app.domain.vocab import StepStatus, TaskKind, TaskStatus

_TERMINAL = ("succeeded", "partially_succeeded", "failed", "cancelled")


class TaskRepo:
    def __init__(self, conn):
        self.c = conn

    # ---- tasks ----
    def create(self, *, kind: TaskKind | str, user_id: UUID | None, input: dict[str, Any],
               idempotency_key: str | None = None, parent_task_id: UUID | None = None,
               max_attempts: int = 3) -> dict:
        """Insert a queued task. Same idempotency_key returns the existing task (created=False)."""
        kind = TaskKind(kind)
        row = self.c.execute(
            """insert into public.ai_tasks (kind, user_id, input, idempotency_key, parent_task_id, max_attempts)
               values (%s, %s, %s, %s, %s, %s)
               on conflict (idempotency_key) where idempotency_key is not null do nothing
               returning *, true as created""",
            (kind.value, user_id, Jsonb(input), idempotency_key, parent_task_id, max_attempts)).fetchone()
        if row:
            return row
        return self.c.execute("select *, false as created from public.ai_tasks where idempotency_key = %s",
                              (idempotency_key,)).fetchone()

    def get(self, task_id: UUID, user_id: UUID | None = None) -> dict | None:
        if user_id is None:
            return self.c.execute("select * from public.ai_tasks where id = %s", (task_id,)).fetchone()
        return self.c.execute("select * from public.ai_tasks where id = %s and user_id = %s",
                              (task_id, user_id)).fetchone()

    def get_visible(self, task_id: UUID, user_id: UUID) -> dict | None:
        """B6: the user's own task, or a SHARED research task (kind resolve_dish, user_id NULL). Research tasks are
        global per dish and contain no user data, so any signed-in user may read their status and events
        (value.upgraded). They cannot be resumed or cancelled by users."""
        return self.c.execute(
            """select * from public.ai_tasks where id = %s
                  and (user_id = %s or (user_id is null and kind = 'resolve_dish'))""", (task_id, user_id)).fetchone()

    def claim(self, worker: str, lease_seconds: int = 60, kinds: list[str] | None = None) -> dict | None:
        """Claim one due task: queued, or running with an expired lease (crashed worker). SKIP LOCKED."""
        return self.c.execute(
            """with c as (
                 select id from public.ai_tasks
                  where available_at <= now()
                    and (status = 'queued' or (status = 'running' and lease_until < now()))
                    and attempts < max_attempts
                    and (%(kinds)s::text[] is null or kind = any(%(kinds)s::text[]))
                  order by available_at
                  limit 1
                  for update skip locked)
               update public.ai_tasks t
                  set status = 'running', locked_by = %(w)s, attempts = t.attempts + 1,
                      lease_until = now() + make_interval(secs => %(lease)s), updated_at = now()
                 from c where t.id = c.id
               returning t.*""",
            {"w": worker, "lease": lease_seconds, "kinds": kinds}).fetchone()

    def heartbeat(self, task_id: UUID, worker: str, lease_seconds: int = 60) -> bool:
        r = self.c.execute(
            """update public.ai_tasks set lease_until = now() + make_interval(secs => %s), updated_at = now()
                where id = %s and locked_by = %s and status = 'running' returning id""",
            (lease_seconds, task_id, worker)).fetchone()
        return r is not None

    def advance_cursor(self, task_id: UUID, cursor: int) -> None:
        self.c.execute("update public.ai_tasks set cursor = greatest(cursor, %s), updated_at = now() where id = %s",
                       (cursor, task_id))

    def set_status(self, task_id: UUID, status: TaskStatus | str, *, result: dict | None = None,
                   error: dict | None = None) -> dict | None:
        """Move to a non-retry status. Terminal statuses set finished_at and release the lease.
        A task already terminal is not changed (returns None) — cancel/finish races are harmless."""
        s = TaskStatus(status)
        return self.c.execute(
            """update public.ai_tasks
                  set status = %(s)s, result = coalesce(%(r)s, result), error = coalesce(%(e)s, error),
                      finished_at = case when %(s)s = any(%(term)s) then now() else finished_at end,
                      lease_until = case when %(s)s = any(%(term)s) or %(s)s = 'waiting_user' then null
                                         else lease_until end,
                      locked_by   = case when %(s)s = any(%(term)s) or %(s)s = 'waiting_user' then null
                                         else locked_by end,
                      updated_at = now()
                where id = %(id)s and status <> all(%(term)s)
            returning *""",
            {"s": s.value, "r": Jsonb(result) if result is not None else None,
             "e": Jsonb(error) if error is not None else None, "id": task_id, "term": list(_TERMINAL)}).fetchone()

    def retry_later(self, task_id: UUID, error: dict, backoff_seconds: int) -> dict:
        """Transient failure: back to queued with backoff, or 'failed' once attempts are exhausted.
        Completed steps are kept, so the next run resumes from the cursor."""
        return self.c.execute(
            """update public.ai_tasks
                  set status = case when attempts >= max_attempts then 'failed' else 'queued' end,
                      finished_at = case when attempts >= max_attempts then now() else null end,
                      available_at = now() + make_interval(secs => %s),
                      error = %s, lease_until = null, locked_by = null, updated_at = now()
                where id = %s
            returning *""", (backoff_seconds, Jsonb(error), task_id)).fetchone()

    def resume(self, task_id: UUID, user_id: UUID, extra_input: dict | None = None) -> dict | None:
        """User-initiated resume of waiting_user / failed (not cancelled). Grants one more attempt."""
        return self.c.execute(
            """update public.ai_tasks
                  set status = 'queued', available_at = now(), finished_at = null,
                      max_attempts = greatest(max_attempts, attempts + 1),
                      input = input || %s, updated_at = now()
                where id = %s and user_id = %s and status in ('waiting_user','failed')
            returning *""", (Jsonb(extra_input or {}), task_id, user_id)).fetchone()

    def cancel(self, task_id: UUID, user_id: UUID) -> dict | None:
        return self.c.execute(
            """update public.ai_tasks set status = 'cancelled', finished_at = now(), lease_until = null,
                      locked_by = null, updated_at = now()
                where id = %s and user_id = %s and status not in ('succeeded','partially_succeeded','failed','cancelled')
            returning *""", (task_id, user_id)).fetchone()

    def list_active(self, user_id: UUID, limit: int = 10) -> list[dict]:
        """Resume cards on app open: anything not finished, plus failures from the last 24 h.
        B8: background precompute (precompute_picks) is not user work → never a resume card."""
        return self.c.execute(
            """select * from public.ai_tasks
                where user_id = %s and expires_at > now() and kind <> 'precompute_picks'
                  and (status in ('queued','running','waiting_user')
                       or (status = 'failed' and updated_at > now() - interval '24 hours'))
                order by updated_at desc limit %s""", (user_id, limit)).fetchall()

    # ---- steps ----
    def get_steps(self, task_id: UUID) -> list[dict]:
        return self.c.execute("select * from public.ai_task_steps where task_id = %s order by step_no",
                              (task_id,)).fetchall()

    def start_step(self, task_id: UUID, step_no: int, name: str, *, user_id: UUID | None,
                   input_hash: str | None = None) -> dict:
        """Upsert a step to running. A succeeded step with the same input_hash is returned untouched
        (caller skips it — this is what makes resume cheap)."""
        return self.c.execute(
            """insert into public.ai_task_steps (task_id, step_no, user_id, name, status, input_hash, attempts, started_at)
               values (%(t)s, %(n)s, %(u)s, %(name)s, 'running', %(h)s, 1, now())
               on conflict (task_id, step_no) do update
                  set status = case when ai_task_steps.status = 'succeeded'
                                     and ai_task_steps.input_hash is not distinct from excluded.input_hash
                                    then ai_task_steps.status else 'running' end,
                      attempts = case when ai_task_steps.status = 'succeeded'
                                       and ai_task_steps.input_hash is not distinct from excluded.input_hash
                                      then ai_task_steps.attempts else ai_task_steps.attempts + 1 end,
                      input_hash = excluded.input_hash,
                      started_at = coalesce(ai_task_steps.started_at, now()),
                      error = null
               returning *""",
            {"t": task_id, "n": step_no, "u": user_id, "name": name, "h": input_hash}).fetchone()

    def finish_step(self, task_id: UUID, step_no: int, status: StepStatus | str, *, output: Any = None,
                    error: dict | None = None, external_ref: str | None = None) -> dict:
        s = StepStatus(status)
        return self.c.execute(
            """update public.ai_task_steps
                  set status = %s, output = coalesce(%s, output), error = %s,
                      external_ref = coalesce(%s, external_ref),
                      finished_at = case when %s in ('succeeded','failed','skipped') then now() else finished_at end
                where task_id = %s and step_no = %s returning *""",
            (s.value, Jsonb(output) if output is not None else None, Jsonb(error) if error else None,
             external_ref, s.value, task_id, step_no)).fetchone()

    def set_external_ref(self, task_id: UUID, step_no: int, external_ref: str) -> None:
        """Record a remote job/session id BEFORE awaiting it, so a crashed worker can re-attach."""
        self.c.execute("update public.ai_task_steps set external_ref = %s where task_id = %s and step_no = %s",
                       (external_ref, task_id, step_no))

    # ---- events (SSE replay) ----
    def append_event(self, task_id: UUID, type_: str, data: dict | None = None,
                     user_id: UUID | None = None) -> dict:
        """Assign the next seq under a row lock on the task (one writer per task at a time)."""
        t = self.c.execute("select user_id from public.ai_tasks where id = %s for update", (task_id,)).fetchone()
        if t is None:
            raise LookupError(f"task {task_id} not found")
        return self.c.execute(
            """insert into public.ai_task_events (task_id, user_id, seq, type, data)
               select %s, %s, coalesce(max(seq), 0) + 1, %s, %s
                 from public.ai_task_events where task_id = %s
               returning *""",
            (task_id, user_id or t["user_id"], type_, Jsonb(data or {}), task_id)).fetchone()

    def events_since(self, task_id: UUID, after_seq: int = 0, limit: int = 500) -> list[dict]:
        return self.c.execute(
            "select * from public.ai_task_events where task_id = %s and seq > %s order by seq limit %s",
            (task_id, after_seq, limit)).fetchall()

    def reap_exhausted(self) -> int:
        """A worker that crashed on its LAST attempt leaves a 'running' task that claim() will never
        pick again (attempts = max). Mark those failed so the user sees a resume card."""
        cur = self.c.execute(
            """update public.ai_tasks
                  set status = 'failed', finished_at = now(), lease_until = null, locked_by = null,
                      error = coalesce(error, '{"code": "lease_expired"}'::jsonb), updated_at = now()
                where status = 'running' and lease_until < now() and attempts >= max_attempts""")
        return cur.rowcount

    def reap_exhausted_ids(self) -> list:
        """B3: same as reap_exhausted but returns the ids so the caller can append `task.failed` events."""
        rows = self.c.execute(
            """update public.ai_tasks
                  set status = 'failed', finished_at = now(), lease_until = null, locked_by = null,
                      error = coalesce(error, '{"code": "lease_expired", "retryable": true}'::jsonb), updated_at = now()
                where status = 'running' and lease_until < now() and attempts >= max_attempts
            returning id""").fetchall()
        return [r["id"] for r in rows]

    def purge_expired(self) -> int:
        """Housekeeping: drop finished tasks past expires_at (steps/events cascade)."""
        cur = self.c.execute(
            "delete from public.ai_tasks where expires_at < now() and status = any(%s)", (list(_TERMINAL),))
        return cur.rowcount
