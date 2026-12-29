"""Durable task runner (B3). Every multi-step AI operation is an `ai_tasks` row with ordered steps.

Model
-----
* A TaskDef names its ordered steps (`steps(input) -> [StepDef]`; the list may depend on the input, e.g.
  one `read_page_N` step per menu page). Each step is a checkpoint: its DB writes, its `finish_step`
  row, its events and any outbox rows commit in ONE transaction. A crash before that commit loses only
  the in-flight step; external side effects never happen outside the outbox.
* Step input hash = sha256(previous step hash + step name + canonical step key). On re-run, a step whose
  row is `succeeded` with the same hash is skipped and its stored output reused. Changing an early
  step's key (e.g. user edits) changes every later hash, so downstream steps re-run.
* Leases: `claim()` sets `lease_until`; a heartbeat thread extends it. If the process dies, the lease
  expires and any worker reclaims the task (`claim` reclaims expired running tasks). Before every
  checkpoint the runner re-checks ownership (`locked_by` + `running`) under the task row lock, so a
  worker that lost its lease or was cancelled never commits.
* Failures: retryable (provider timeouts, circuit open, connection errors, RetryableStepError) →
  `retry_later` with exponential backoff until `max_attempts`; anything else fails the task.
  `optional` steps that fail permanently are recorded as failed and the task ends `partially_succeeded`.
* Early stop (B4): a step returning `{"__stop__": True, ...}` ends the step list after its checkpoint; on a
  re-run the stored output stops at the same place.
* `WaitForUser` parks the task in `waiting_user` (lease released). `TaskRepo.resume` (merging only the
  TaskDef's `resume_keys`) re-queues it; succeeded steps are skipped.
* Events (CONTRACTS §4.1): task.started, step.started, step.finished, step.failed, waiting_user,
  task.finished, task.failed, plus anything a step emits via `ctx.emit` (committed with its checkpoint).
"""
from __future__ import annotations

import hashlib
import json
import logging
import random
import socket
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

import psycopg

from app.core import obs, usage
from app.db.conn_v3 import ConnFactory
from app.db.repos.tasks import TaskRepo
from app.domain.contracts import EventType
from app.domain.vocab import StepStatus, TaskKind, TaskStatus
from app.providers.resilience import ProviderError

log = logging.getLogger("biteme.tasks")


# ---------------------------------------------------------------- step outcomes
class WaitForUser(Exception):
    """Raise from a step to park the task until the user resumes it."""

    def __init__(self, reason: str, card: dict | None = None, output: Any = None):
        super().__init__(reason)
        self.reason, self.card, self.output = reason, card, output


STOP = "__stop__"


def _stops(out: Any) -> bool:
    """B4: a step whose output dict has `__stop__: true` ends the task's step list (remaining steps are never
    created). Used by assistant_turn, whose step list is an upper bound (max 6 model steps)."""
    return isinstance(out, dict) and out.get(STOP) is True


class RetryableStepError(Exception):
    pass


class PermanentStepError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _is_retryable(e: BaseException) -> bool:
    if isinstance(e, PermanentStepError):
        return False
    if isinstance(e, ProviderError):
        return e.retryable
    return isinstance(e, (RetryableStepError, TimeoutError, ConnectionError, psycopg.OperationalError))


def _err(e: BaseException) -> dict:
    code = getattr(e, "code", None) or ("provider_unavailable" if isinstance(e, ProviderError) else
                                         "retryable" if _is_retryable(e) else "internal")
    return {"code": code, "message": str(e)[:500], "retryable": _is_retryable(e)}


# ---------------------------------------------------------------- definitions
@dataclass
class StepContext:
    task: dict
    input: dict
    outputs: dict[str, Any]           # name -> output of earlier steps (incl. skipped ones)
    step_no: int
    step_name: str
    conn: psycopg.Connection
    services: dict[str, Any]
    _events: list[tuple[str, dict]] = field(default_factory=list)
    _external_ref: str | None = None
    _factory: Any = None

    @property
    def task_id(self):
        return self.task["id"]

    @property
    def user_id(self):
        return self.task["user_id"]

    def emit(self, type_: EventType | str, data: dict) -> None:
        """Queued; written to ai_task_events in the step's checkpoint transaction."""
        self._events.append((EventType(type_).value, data))

    def emit_live(self, type_: EventType | str, data: dict) -> None:
        """B4: write an event NOW (own autocommit connection) — for progressive UI inside a long step
        (streamed text, cards as they are verified). Carries `step_no`; if the step is re-run after a
        crash its live events repeat with the same step_no and clients replace, not append, them."""
        if self._factory is None:
            self.emit(type_, data)
            return
        with self._factory(autocommit=True) as c2:
            TaskRepo(c2).append_event(self.task_id, EventType(type_).value, {**data, "step_no": self.step_no})

    def set_external_ref(self, ref: str) -> None:
        """Remote job id (Doc AI job, Managed Agent session). Committed immediately so a crashed worker
        can re-attach instead of starting the remote job again."""
        self._external_ref = ref
        TaskRepo(self.conn).set_external_ref(self.task_id, self.step_no, ref)
        self.conn.commit()


@dataclass
class StepDef:
    name: str
    fn: Callable[[StepContext], Any]
    key: Callable[[dict], Any] | None = None     # part of the task input this step depends on (default: all)
    optional: bool = False


@dataclass
class TaskDef:
    kind: TaskKind
    steps: Callable[[dict], list[StepDef]]
    finish: Callable[[dict, dict], dict] | None = None   # (input, outputs) -> result
    max_attempts: int = 3
    resume_keys: frozenset[str] = frozenset()             # input keys a user resume may set
    on_failed: Callable[[Any, dict, dict], None] | None = None   # (conn, task, error) in the failing txn


TASKS: dict[str, TaskDef] = {}


def register_task(td: TaskDef) -> TaskDef:
    TASKS[TaskKind(td.kind).value] = td
    return td


def _canon(x: Any) -> str:
    return json.dumps(x, sort_keys=True, separators=(",", ":"), default=str)


def step_hash(prev: str, name: str, key: Any) -> str:
    return hashlib.sha256(f"{prev}|{name}|{_canon(key)}".encode()).hexdigest()


# ---------------------------------------------------------------- heartbeat
class _Heartbeat(threading.Thread):
    def __init__(self, factory: ConnFactory, task_id, worker: str, lease: int, every: float):
        super().__init__(daemon=True, name=f"hb-{task_id}")
        self.factory, self.task_id, self.worker, self.lease, self.every = factory, task_id, worker, lease, every
        self.stop_evt = threading.Event()
        self.lost = threading.Event()

    def run(self):
        try:
            with self.factory(autocommit=True) as c:
                repo = TaskRepo(c)
                while not self.stop_evt.wait(self.every):
                    if not repo.heartbeat(self.task_id, self.worker, self.lease):
                        self.lost.set()
                        return
        except Exception:                      # DB blip: the ownership check at checkpoint decides
            log.exception("heartbeat failed for %s", self.task_id)

    def stop(self):
        self.stop_evt.set()


# ---------------------------------------------------------------- runner
class TaskRunner:
    def __init__(self, factory: ConnFactory, *, services: dict[str, Any] | None = None,
                 worker_id: str | None = None, lease_seconds: int = 30, heartbeat_seconds: float = 10,
                 backoff_base: float = 2.0, backoff_cap: float = 300.0):
        self.factory = factory
        self.services = services if services is not None else {}
        self.worker = worker_id or f"{socket.gethostname()}:{uuid.uuid4().hex[:8]}"
        self.lease, self.hb_every = lease_seconds, heartbeat_seconds
        self.backoff_base, self.backoff_cap = backoff_base, backoff_cap

    # ---- start (caller owns the transaction) ----
    @staticmethod
    def start(conn, *, kind: TaskKind | str, user_id, input: dict, idempotency_key: str | None = None,
              max_attempts: int | None = None) -> dict:
        """Create (or return the existing) task. The idempotency key is scoped per user."""
        td = TASKS[TaskKind(kind).value]
        repo = TaskRepo(conn)
        key = f"{user_id}:{kind}:{idempotency_key}" if idempotency_key else None
        row = repo.create(kind=kind, user_id=user_id, input=input, idempotency_key=key,
                          max_attempts=max_attempts or td.max_attempts)
        if row["created"]:
            repo.append_event(row["id"], EventType.task_started.value, {"kind": TaskKind(kind).value})
        return row

    # ---- worker ----
    def work_once(self, kinds: list[str] | None = None) -> Any:
        """Claim and run one task. Returns the task id or None when nothing is due."""
        with self.factory() as c:
            row = TaskRepo(c).claim(self.worker, self.lease, kinds or list(TASKS))
        if row is None:
            return None
        self.run(row)
        return row["id"]

    def run_forever(self, stop: threading.Event, poll: float = 0.5, kinds: list[str] | None = None) -> None:
        while not stop.is_set():
            try:
                if self.work_once(kinds) is None:
                    stop.wait(poll)
            except Exception:
                log.exception("task worker loop error")
                stop.wait(poll * 4)

    def run_inline(self, conn, task: dict) -> dict:
        """Claim a just-created task (committed by the caller) and run it in this thread — for fast,
        short tasks (log_draft) so the request returns the result directly. Falls back to the worker if
        already claimed. Returns the fresh task row."""
        claimed = conn.execute(
            """update public.ai_tasks set status = 'running', locked_by = %s, attempts = attempts + 1,
                      lease_until = now() + make_interval(secs => %s), updated_at = now()
                where id = %s and status = 'queued' and attempts < max_attempts returning *""",
            (self.worker, self.lease, task["id"])).fetchone()
        conn.commit()
        if claimed:
            self.run(claimed)
        return TaskRepo(conn).get(task["id"])

    # ---- one task ----
    def _owned(self, c, task_id) -> bool:
        r = c.execute("select status, locked_by from public.ai_tasks where id = %s for update",
                      (task_id,)).fetchone()
        return bool(r) and r["status"] == "running" and r["locked_by"] == self.worker

    def _backoff(self, attempts: int) -> int:
        return int(min(self.backoff_cap, self.backoff_base * 2 ** max(0, attempts - 1)) + random.random())

    def run(self, task: dict) -> str:
        """B9: the whole run is inside a trace scope (task_id, task_kind) and a usage scope (the task's user), so
        logs and ai_usage rows written by steps, tools and providers carry the ids."""
        with obs.scope(task_id=str(task["id"]), task_kind=task["kind"], step_no=None), usage.as_user(task.get("user_id")):
            t0 = time.perf_counter()
            obs.event(log, "task.run", attempt=task.get("attempts"), worker=self.worker)
            out = self._run(task)
            obs.event(log, "task.ended", outcome=out, ms=round((time.perf_counter() - t0) * 1000, 1))
            return out

    def _run(self, task: dict) -> str:
        td = TASKS.get(task["kind"])
        tid = task["id"]
        hb = _Heartbeat(self.factory, tid, self.worker, self.lease, self.hb_every)
        hb.start()
        try:
            with self.factory() as c:
                repo = TaskRepo(c)
                if td is None:
                    repo.set_status(tid, TaskStatus.failed, error={"code": "unknown_kind", "message": task["kind"],
                                                                    "retryable": False})
                    repo.append_event(tid, EventType.task_failed.value,
                                      {"error": {"code": "unknown_kind", "message": task["kind"], "retryable": False}})
                    c.commit()
                    return "failed"
                return self._run_steps(c, repo, td, task, hb)
        finally:
            hb.stop()

    def _run_steps(self, c, repo: TaskRepo, td: TaskDef, task: dict, hb: _Heartbeat) -> str:
        tid, uid, inp = task["id"], task["user_id"], task["input"] or {}
        outputs: dict[str, Any] = {}
        failed_optional: list[str] = []
        prev = ""
        prior = {s["step_no"]: s for s in repo.get_steps(tid)}
        c.commit()
        for no, sd in enumerate(td.steps(inp), start=1):
            h = step_hash(prev, sd.name, sd.key(inp) if sd.key else inp)
            prev = h
            p = prior.get(no)
            if sd.optional and p and p["status"] == StepStatus.skipped.value and p["input_hash"] == h:
                failed_optional.append(sd.name)          # gave up on it earlier: don't retry on resume
                outputs[sd.name] = None
                continue
            # ---- open the step, or skip it when it already succeeded with the same input ----
            if hb.lost.is_set() or not self._owned(c, tid):
                c.rollback()
                return "lost"
            st = repo.start_step(tid, no, sd.name, user_id=uid, input_hash=h)
            if st["status"] == StepStatus.succeeded.value:
                outputs[sd.name] = st["output"]
                c.commit()
                if _stops(st["output"]):
                    break
                continue
            repo.append_event(tid, EventType.step_started.value, {"step_no": no, "name": sd.name})
            c.commit()
            ctx = StepContext(task=task, input=inp, outputs=outputs, step_no=no, step_name=sd.name, conn=c,
                              services=self.services, _factory=self.factory)
            st_scope = obs.scope(step_no=no, step=sd.name)
            st_scope.__enter__()
            t_step = time.perf_counter()
            try:
                out = sd.fn(ctx)
            except WaitForUser as w:
                st_scope.__exit__(None, None, None)
                # the step's writes so far (e.g. a status column) commit with the waiting checkpoint
                if not self._owned(c, tid):
                    c.rollback()
                    return "lost"
                repo.finish_step(tid, no, StepStatus.waiting_user, output=w.output)
                repo.advance_cursor(tid, no - 1)
                self._flush(repo, tid, ctx)
                repo.set_status(tid, TaskStatus.waiting_user)
                data = {"reason": w.reason}
                if w.card is not None:
                    data["card"] = w.card
                repo.append_event(tid, EventType.waiting_user.value, data)
                c.commit()
                return "waiting_user"
            except Exception as e:                         # noqa: BLE001 — classified here
                c.rollback()
                err = _err(e)
                log.warning("step.failed", extra={"data": {"name": sd.name, "error": err,
                                                            "ms": round((time.perf_counter() - t_step) * 1000, 1)}})
                st_scope.__exit__(None, None, None)
                if not self._owned(c, tid):
                    c.rollback()
                    return "lost"
                last_attempt = task["attempts"] >= task["max_attempts"]
                will_retry = err["retryable"] and not last_attempt
                # an optional step we give up on is 'skipped' (with its error) so a later resume won't retry it
                repo.finish_step(tid, no, StepStatus.skipped if (sd.optional and not will_retry) else StepStatus.failed,
                                 error=err)
                repo.append_event(tid, EventType.step_failed.value, {"step_no": no, "name": sd.name, "error": err})
                if will_retry:
                    repo.retry_later(tid, err, self._backoff(task["attempts"]))
                    c.commit()
                    return "retry"
                if sd.optional:
                    c.commit()
                    failed_optional.append(sd.name)
                    outputs[sd.name] = None
                    continue
                repo.set_status(tid, TaskStatus.failed, error=err)
                repo.append_event(tid, EventType.task_failed.value, {"error": err})
                if td.on_failed:
                    td.on_failed(c, task, err)
                c.commit()
                return "failed"
            # ---- checkpoint: step writes + step row + events commit together ----
            log.info("step.finished", extra={"data": {"name": sd.name,
                                                       "ms": round((time.perf_counter() - t_step) * 1000, 1)}})
            st_scope.__exit__(None, None, None)
            if hb.lost.is_set() or not self._owned(c, tid):
                c.rollback()
                return "lost"
            out = {} if out is None else out
            repo.finish_step(tid, no, StepStatus.succeeded, output=out)
            repo.advance_cursor(tid, no)
            self._flush(repo, tid, ctx)
            repo.append_event(tid, EventType.step_finished.value, {"step_no": no, "name": sd.name})
            c.commit()
            outputs[sd.name] = out
            if _stops(out):
                break                                      # B4: dynamic loops end early (STOP in the output)
        # ---- finish ----
        if not self._owned(c, tid):
            c.rollback()
            return "lost"
        result = td.finish(inp, outputs) if td.finish else {}
        if failed_optional:
            result = {**result, "failed_steps": failed_optional}
        status = TaskStatus.partially_succeeded if failed_optional else TaskStatus.succeeded
        repo.set_status(tid, status, result=result)
        repo.append_event(tid, EventType.task_finished.value, {"status": status.value})
        c.commit()
        return status.value

    @staticmethod
    def _flush(repo: TaskRepo, tid, ctx: StepContext) -> None:
        for t, d in ctx._events:
            repo.append_event(tid, t, d)
        ctx._events.clear()


# ---------------------------------------------------------------- user controls (caller owns txn)
def resume_task(conn, task_id, user_id, extra_input: dict | None = None) -> dict | None:
    """Only the TaskDef's resume_keys may be set by a client. Returns None if not resumable."""
    t = TaskRepo(conn).get(task_id, user_id)
    if t is None:
        return None
    td = TASKS.get(t["kind"])
    allowed = td.resume_keys if td else frozenset()
    extra = {k: v for k, v in (extra_input or {}).items() if k in allowed}
    return TaskRepo(conn).resume(task_id, user_id, extra)


def cancel_task(conn, task_id, user_id) -> dict | None:
    repo = TaskRepo(conn)
    row = repo.cancel(task_id, user_id)
    if row:
        err = {"code": "cancelled", "message": "Cancelled by user", "retryable": False}
        repo.append_event(task_id, EventType.task_failed.value, {"error": err})
        td = TASKS.get(row["kind"])
        if td and td.on_failed:
            td.on_failed(conn, row, err)
    return row
