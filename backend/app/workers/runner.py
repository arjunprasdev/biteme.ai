"""In-process job runner. Single backend instance assumed (ARCHITECTURE.md §10.4)."""
import asyncio
import logging

from app.db.repos import scans
from app.services.menu_scan import pipeline

log = logging.getLogger(__name__)
_tasks: set[asyncio.Task] = set()
_sem: asyncio.Semaphore | None = None


def submit_scan(scan_id: str, user_id: str) -> None:
    global _sem
    _sem = _sem or asyncio.Semaphore(2)

    async def _job():
        async with _sem:
            await asyncio.to_thread(pipeline.run, scan_id, user_id)

    t = asyncio.get_running_loop().create_task(_job())
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


def recover_stale() -> None:
    for r in scans.stale_running():
        scans.set_status(str(r["id"]), "failed", 100, "Interrupted by a server restart. Please scan again.")
