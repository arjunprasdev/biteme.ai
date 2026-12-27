"""psycopg 3 connection pool to Supabase Postgres (service connection, bypasses RLS:
every repository query MUST filter by user_id)."""
from contextlib import contextmanager
from functools import lru_cache

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.core.config import get_settings


@lru_cache
def pool() -> ConnectionPool:
    return ConnectionPool(get_settings().database_url, min_size=1, max_size=8,
                          kwargs={"row_factory": dict_row, "prepare_threshold": None},
                          open=True, timeout=10)


@contextmanager
def tx():
    with pool().connection() as conn:
        with conn.transaction():
            yield conn


def fetch_one(sql: str, params=None):
    with pool().connection() as c:
        return c.execute(sql, params or {}).fetchone()


def fetch_all(sql: str, params=None):
    with pool().connection() as c:
        return c.execute(sql, params or {}).fetchall()


def execute(sql: str, params=None):
    with pool().connection() as c:
        c.execute(sql, params or {})
