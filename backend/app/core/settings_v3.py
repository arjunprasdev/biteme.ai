"""B3 runtime settings (env). Merge into v1 `app.config` settings if it has a settings object."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


def _b(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class V3Settings:
    database_url: str
    env: str                       # 'production' | 'development' | 'test'
    undo_seconds: int              # DB undo window (UI shows its own 10 s toast; CONTRACTS §4.4)
    lease_seconds: int             # task lease; a crashed worker's task is reclaimable after this
    heartbeat_seconds: float       # must be < lease_seconds / 2
    inproc_worker: bool            # run the task worker + outbox dispatcher inside the API process
    worker_poll_seconds: float
    dispatch_interval_seconds: float
    sse_poll_seconds: float
    sse_max_seconds: float         # a stream closes after this; EventSource reconnects with Last-Event-ID
    cron_secret: str | None


@lru_cache(maxsize=1)
def get_settings() -> V3Settings:
    s = V3Settings(
        database_url=os.environ.get("DATABASE_URL", ""),
        env=os.environ.get("BITEME_ENV", "development"),
        undo_seconds=int(os.environ.get("BITEME_UNDO_SECONDS", "30")),
        lease_seconds=int(os.environ.get("BITEME_TASK_LEASE_SECONDS", "30")),
        heartbeat_seconds=float(os.environ.get("BITEME_TASK_HEARTBEAT_SECONDS", "10")),
        inproc_worker=_b("BITEME_INPROC_WORKER", True),
        worker_poll_seconds=float(os.environ.get("BITEME_WORKER_POLL_SECONDS", "0.5")),
        dispatch_interval_seconds=float(os.environ.get("BITEME_DISPATCH_INTERVAL_SECONDS", "15")),
        sse_poll_seconds=float(os.environ.get("BITEME_SSE_POLL_SECONDS", "0.3")),
        sse_max_seconds=float(os.environ.get("BITEME_SSE_MAX_SECONDS", "120")),
        cron_secret=os.environ.get("CRON_SECRET") or None,
    )
    if s.heartbeat_seconds * 2 > s.lease_seconds:
        raise ValueError("BITEME_TASK_HEARTBEAT_SECONDS must be at most half of BITEME_TASK_LEASE_SECONDS")
    return s
