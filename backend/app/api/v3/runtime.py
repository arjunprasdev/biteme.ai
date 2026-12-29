"""Wires B3 into a FastAPI app.

    from app.api.v3.runtime import install_v3
    install_v3(app)                     # in v1 app/main.py, after the v1 routers

`install_v3` mounts the task + action routers, builds the runner/executor/senders, and — when
BITEME_INPROC_WORKER=1 (default) — starts a task worker thread and an outbox dispatch thread in the
API process (matches v1's in-process scheduler). For separate workers set BITEME_INPROC_WORKER=0 and run
`python -m app.workers.task_worker`.

Services (all optional; pass real v1 adapters when merging):
  resolver_factory(conn) -> NutritionResolver     menu_reader (read_page/read_text)
  menu_ranker(conn, user_id, items, input)         targets_for(conn, user_id, goal_type) -> targets
  validate_targets(conn, user_id, type, targets)   push_client.send(subscription, payload)
  habit_rebuild(conn, user_id)
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI

# importing registers handlers and task kinds
import app.actions.handlers.followups  # noqa: F401
import app.actions.handlers.intake  # noqa: F401
import app.actions.handlers.menu  # noqa: F401
import app.actions.handlers.misc  # noqa: F401
import app.actions.handlers.profile  # noqa: F401
import app.tasks.log_draft  # noqa: F401
import app.tasks.menu_review  # noqa: F401
from app.actions.executor import ActionExecutor
from app.core.settings_v3 import V3Settings, get_settings
from app.db.conn_v3 import ConnFactory, connect, factory_for
from app.services.outbox.dispatcher import Sender, habits_rebuild_sender, push_sender, run_dispatch_cycle
from app.tasks.runner import TaskRunner

log = logging.getLogger("biteme.v3")


@dataclass
class V3Runtime:
    settings: V3Settings
    factory: ConnFactory
    runner: TaskRunner
    executor: ActionExecutor
    senders: dict[str, Sender]
    services: dict[str, Any]
    _stop: threading.Event = field(default_factory=threading.Event)
    _threads: list[threading.Thread] = field(default_factory=list)

    def start_background(self) -> None:
        s = self.settings
        t1 = threading.Thread(target=self.runner.run_forever, args=(self._stop, s.worker_poll_seconds),
                              daemon=True, name="v3-task-worker")

        def dispatch_loop():
            while not self._stop.wait(s.dispatch_interval_seconds):
                try:
                    run_dispatch_cycle(self.factory, self.senders)
                except Exception:
                    log.exception("dispatch cycle failed")
        t2 = threading.Thread(target=dispatch_loop, daemon=True, name="v3-dispatcher")
        self._threads = [t1, t2]
        for t in self._threads:
            t.start()

    def stop_background(self, timeout: float = 5.0) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout)


def build_runtime(settings: V3Settings | None = None, *, dsn: str | None = None,
                  services: dict[str, Any] | None = None) -> V3Runtime:
    s = settings or get_settings()
    factory = factory_for(dsn) if dsn else connect
    svc: dict[str, Any] = dict(services or {})
    runner = TaskRunner(factory, services=svc, lease_seconds=s.lease_seconds, heartbeat_seconds=s.heartbeat_seconds)
    executor = ActionExecutor(svc, undo_seconds=s.undo_seconds)
    svc.setdefault("runner", runner)
    svc.setdefault("executor", executor)
    senders: dict[str, Sender] = {}
    if svc.get("push_client") is not None:
        senders["push"] = push_sender(svc["push_client"])
    if svc.get("habit_rebuild") is not None:
        senders["analytics"] = habits_rebuild_sender(svc["habit_rebuild"])
    return V3Runtime(settings=s, factory=factory, runner=runner, executor=executor, senders=senders, services=svc)


def install_v3(app: FastAPI, runtime: V3Runtime | None = None, *, include_internal: bool = False) -> V3Runtime:
    from app.api.v3 import actions, internal, tasks
    rt = runtime or build_runtime()
    app.state.v3 = rt
    app.include_router(tasks.router)
    app.include_router(actions.router)
    if include_internal:
        app.include_router(internal.router)
    if rt.settings.inproc_worker:
        app.router.on_startup.append(rt.start_background)
        app.router.on_shutdown.append(rt.stop_background)
    return rt
