from __future__ import annotations

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import get_settings

_pool: AsyncConnectionPool | None = None


async def open_pool() -> AsyncConnectionPool:
    global _pool
    if _pool is None:
        s = get_settings()
        # prepare_threshold=None keeps us compatible with Supabase's pgbouncer/transaction pooler
        _pool = AsyncConnectionPool(s.database_url, min_size=1, max_size=10, open=False,
                                    kwargs={"row_factory": dict_row, "prepare_threshold": None})
        await _pool.open()
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def get_pool() -> AsyncConnectionPool:
    if _pool is None:
        raise RuntimeError("DB pool not opened")
    return _pool
