"""Apply supabase/migrations/*.sql in order, then apply them all again, to prove a fresh database migrates cleanly
and every file is idempotent. Finishes by checking the columns the backend repositories need (app.db.schema).

  cd backend
  python -m scripts.check_migrations --database-url "$FRESH_DB_URL"                  # a fresh Supabase project
  python -m scripts.check_migrations --database-url postgresql://localhost:55432/check --plain-postgres

--plain-postgres creates minimal stand-ins for what Supabase provides (auth.users, auth.uid(), storage.buckets and,
when pgvector is not installed, a placeholder `vector` type) so the files can be checked on a local Postgres.
Never use it against Supabase. Each file runs in its own transaction, like the Supabase SQL editor.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db.schema import REQUIRED_COLUMNS  # noqa: E402

MIGRATIONS = ROOT.parent / "supabase" / "migrations"
PGVECTOR = "create extension if not exists vector;"
SUPABASE_SHIM = """
create schema if not exists auth;
create table if not exists auth.users (id uuid primary key default gen_random_uuid(), email text);
create or replace function auth.uid() returns uuid language sql stable
  as $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
create schema if not exists storage;
create table if not exists storage.buckets (id text primary key, name text not null, public boolean default false,
  file_size_limit bigint, allowed_mime_types text[]);
"""
VECTOR_PLACEHOLDER = """
do $$ begin
  if not exists (select 1 from pg_type where typname = 'vector') then
    create domain public.vector as real[];
  end if;
end $$;
"""


async def apply(conn: psycopg.AsyncConnection, path: Path, *, vector_placeholder: bool) -> float:
    sql = path.read_text(encoding="utf-8")
    if vector_placeholder:
        sql = sql.replace(PGVECTOR, "-- plain-postgres check: pgvector unavailable, placeholder `vector` type in use")
    t0 = time.perf_counter()
    async with conn.transaction():
        await conn.execute(sql)
    return (time.perf_counter() - t0) * 1000


async def missing_columns(conn: psycopg.AsyncConnection) -> list[str]:
    cur = await conn.execute("select table_name, column_name from information_schema.columns where table_schema='public'")
    found: dict[str, set[str]] = {}
    for table, column in await cur.fetchall():
        found.setdefault(table, set()).add(column)
    return [f"{t}.{c}" for t, cols in REQUIRED_COLUMNS.items() for c in sorted(cols - found.get(t, set()))]


async def main(args: argparse.Namespace) -> int:
    files = sorted(MIGRATIONS.glob("[0-9][0-9][0-9]_*.sql"))
    async with await psycopg.AsyncConnection.connect(args.database_url, autocommit=True) as conn:
        vector_placeholder = False
        if args.plain_postgres:
            await conn.execute(SUPABASE_SHIM)
            cur = await conn.execute("select 1 from pg_available_extensions where name = 'vector'")
            if await cur.fetchone() is None:
                await conn.execute(VECTOR_PLACEHOLDER)
                vector_placeholder = True
                print("note: pgvector is not installed; 007 runs with a placeholder `vector` type")
        for run in (1, 2):
            for path in files:
                try:
                    ms = await apply(conn, path, vector_placeholder=vector_placeholder)
                except psycopg.Error as exc:
                    print(f"FAIL  run {run}  {path.name}: {exc}")
                    return 1
                print(f"ok    run {run}  {path.name:36} {ms:7.0f} ms")
        missing = await missing_columns(conn)
        if missing:
            print(f"FAIL  backend columns missing after migrations: {', '.join(missing)}")
            return 1
        cur = await conn.execute("select count(*) from information_schema.tables where table_schema='public'")
        print(f"ok    {len(files)} files applied twice; {(await cur.fetchone())[0]} public tables; "
              f"all {sum(map(len, REQUIRED_COLUMNS.values()))} backend columns present")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="python -m scripts.check_migrations")
    ap.add_argument("--database-url", required=True, help="a FRESH database (migrations are applied twice)")
    ap.add_argument("--plain-postgres", action="store_true", help="local Postgres: create Supabase stand-ins first")
    sys.exit(asyncio.run(main(ap.parse_args())))
