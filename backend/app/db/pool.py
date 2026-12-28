from __future__ import annotations

from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import get_settings

DatabasePool = AsyncConnectionPool[AsyncConnection[DictRow]]

_pool: DatabasePool | None = None


async def open_pool() -> DatabasePool:
    global _pool
    if _pool is None:
        s = get_settings()
        if not s.database_url:
            raise RuntimeError("DATABASE_URL is not configured; set it to the Supabase Postgres session-pooler URL.")
        # prepare_threshold=None keeps us compatible with Supabase's pgbouncer/transaction pooler
        pool = DatabasePool(s.database_url, min_size=1, max_size=10, open=False,
                                   kwargs={"row_factory": dict_row, "prepare_threshold": None})
        try:
            await pool.open()
        except Exception:
            await pool.close()
            raise
        _pool = pool
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def get_pool() -> DatabasePool:
    if _pool is None:
        raise RuntimeError("DB pool not opened")
    return _pool
