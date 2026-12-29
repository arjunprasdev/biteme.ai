"""Fixtures. DB tests need BITEME_TEST_DSN pointing at a THROWAWAY database (it is dropped/recreated
schema-wise). For plain Postgres + pgvector set BITEME_TEST_SHIM=1 (adds Supabase stand-ins).
Without BITEME_TEST_DSN the DB tests are skipped; contract tests still run."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest

DSN = os.environ.get("BITEME_TEST_DSN")
SHIM = os.environ.get("BITEME_TEST_SHIM") == "1"
V1_DIR = os.environ.get("BITEME_TEST_V1_DIR", str(Path(__file__).parent / "db" / "v1_baseline"))


@pytest.fixture(scope="session")
def migrated_dsn():
    if not DSN:
        pytest.skip("BITEME_TEST_DSN not set")
    import psycopg
    from scripts.verify_migrations import SHIM as SHIM_SQL, apply, migration_files
    with psycopg.connect(DSN, autocommit=True) as c:
        c.execute("drop schema if exists public cascade; create schema public;")
        if SHIM:
            c.execute("drop schema if exists auth cascade; drop schema if exists storage cascade;")
    with psycopg.connect(DSN) as c:
        if SHIM:
            c.execute(SHIM_SQL.read_text()); c.commit()
        apply(c, migration_files(Path(V1_DIR) if SHIM else None), SHIM)
    return DSN


@pytest.fixture
def conn(migrated_dsn):
    """One connection per test inside a transaction that is rolled back."""
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(migrated_dsn, row_factory=dict_row) as c:
        yield c
        c.rollback()


@pytest.fixture
def user(conn):
    uid = uuid.uuid4()
    conn.execute("insert into auth.users (id) values (%s)", (uid,))
    conn.execute("insert into public.profiles (user_id) values (%s)", (uid,))
    return uid


# ---------------- B3: committed fixtures for multi-connection tests (worker, SSE, API) ----------------
@pytest.fixture
def cuser(migrated_dsn):
    """A COMMITTED user + profile, deleted (cascade) after the test."""
    from tests.b3_support import drop_user, make_user
    uid = make_user(migrated_dsn)
    yield uid
    drop_user(migrated_dsn, uid)


@pytest.fixture
def factory(migrated_dsn):
    from app.db.conn_v3 import factory_for
    return factory_for(migrated_dsn)
