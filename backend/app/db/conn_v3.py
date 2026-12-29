"""Connection factory for B3 code paths (worker, SSE, actions).

MERGE: if v1 has a pool (`app.db.pool` / `get_conn`), point `connect()` at it. Repos never commit;
callers own the transaction (`with connect() as c:` commits on success and rolls back on error).
"""
from __future__ import annotations

from typing import Callable

import psycopg
from psycopg.rows import dict_row

from app.core.settings_v3 import get_settings

ConnFactory = Callable[..., psycopg.Connection]


def connect(*, autocommit: bool = False, dsn: str | None = None) -> psycopg.Connection:
    url = dsn or get_settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    return psycopg.connect(url, row_factory=dict_row, autocommit=autocommit)


def factory_for(dsn: str) -> ConnFactory:
    """Factory bound to an explicit DSN (tests, workers)."""
    def _f(*, autocommit: bool = False) -> psycopg.Connection:
        return psycopg.connect(dsn, row_factory=dict_row, autocommit=autocommit)
    return _f
