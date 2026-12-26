"""Tiny in-process loop that calls the DB-backed dispatcher. Durable because all state is in Postgres;
if you scale to several instances or go serverless, disable it and use the pg_cron hook instead."""
from __future__ import annotations

import asyncio
import logging

from app.core.config import get_settings
from app.services.reminders.dispatcher import dispatch_due

log = logging.getLogger("scheduler")


class Scheduler:
    def __init__(self, repos):
        self.repos = repos
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def _loop(self) -> None:
        interval = get_settings().scheduler_interval_sec
        while not self._stop.is_set():
            try:
                await dispatch_due(self.repos)
            except Exception:  # noqa: BLE001
                log.exception("dispatch failed")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            await self._task


class Jobs:
    """Fire-and-forget background jobs (menu scan processing). Job *state* is persisted on the scan row."""
    def __init__(self):
        self._tasks: set[asyncio.Task] = set()

    def spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)


jobs = Jobs()
