from __future__ import annotations

import json
from typing import Any

from psycopg.types.json import Jsonb

from app.db.pool import DatabasePool


class Repo:
    def __init__(self, pool: DatabasePool):
        self.pool = pool

    async def one(self, sql: str, params: Any = None) -> dict | None:
        async with self.pool.connection() as c:
            cur = await c.execute(sql, params)
            return await cur.fetchone()

    async def all(self, sql: str, params: Any = None) -> list[dict]:
        async with self.pool.connection() as c:
            cur = await c.execute(sql, params)
            return list(await cur.fetchall())

    async def exec(self, sql: str, params: Any = None) -> int:
        async with self.pool.connection() as c:
            cur = await c.execute(sql, params)
            return cur.rowcount


def J(v: Any) -> Jsonb:
    return Jsonb(json.loads(json.dumps(v, default=str)))

def inserted(row: dict | None) -> dict:
    if row is None:
        raise RuntimeError("Insert returned no row")
    return row
