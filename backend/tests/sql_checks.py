"""Read the live value set of a `col in (...)` CHECK constraint from pg_constraint."""
from __future__ import annotations

import re

from psycopg.rows import tuple_row

_VALS = re.compile(r"'([^']*)'::text")


def live_check_values(conn, table: str, column: str) -> set[str] | None:
    rows = conn.cursor(row_factory=tuple_row).execute(
        """select pg_get_constraintdef(c.oid)
             from pg_constraint c
             join pg_class t on t.oid = c.conrelid
             join pg_namespace n on n.oid = t.relnamespace
            where n.nspname = 'public' and t.relname = %s and c.contype = 'c'""", (table,)).fetchall()
    for (defn,) in rows:
        # e.g. CHECK ((status = ANY (ARRAY['queued'::text, ...])))
        if re.search(rf"\(\(?{re.escape(column)}\s*=\s*ANY", defn):
            return set(_VALS.findall(defn))
    return None
