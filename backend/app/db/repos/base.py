from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from app.db.pool import DatabasePool

Conn = AsyncConnection[DictRow]


class Repo:
    """Every helper takes an optional `conn`: pass the one from `transaction()` to make several repository calls
    (e.g. a state change and its outbox row) commit or roll back together. Without it each call commits alone."""

    def __init__(self, pool: DatabasePool):
        self.pool = pool

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Conn]:
        async with self.pool.connection() as c, c.transaction():
            yield c

    @asynccontextmanager
    async def _use(self, conn: Conn | None, *, tx: bool = False) -> AsyncIterator[Conn]:
        if conn is not None:
            yield conn
        elif tx:
            async with self.transaction() as c:
                yield c
        else:
            async with self.pool.connection() as c:
                yield c

    async def one(self, sql: str, params: Any = None, *, conn: Conn | None = None) -> dict | None:
        async with self._use(conn) as c:
            cur = await c.execute(sql, params)
            return await cur.fetchone()

    async def all(self, sql: str, params: Any = None, *, conn: Conn | None = None) -> list[dict]:
        async with self._use(conn) as c:
            cur = await c.execute(sql, params)
            return list(await cur.fetchall())

    async def exec(self, sql: str, params: Any = None, *, conn: Conn | None = None) -> int:
        async with self._use(conn) as c:
            cur = await c.execute(sql, params)
            return cur.rowcount


def J(v: Any) -> Jsonb:
    return Jsonb(json.loads(json.dumps(v, default=str)))

def inserted(row: dict | None) -> dict:
    if row is None:
        raise RuntimeError("Insert returned no row")
    return row
