from __future__ import annotations

import json
from typing import Any

from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool


class Repo:
    def __init__(self, pool: AsyncConnectionPool):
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
