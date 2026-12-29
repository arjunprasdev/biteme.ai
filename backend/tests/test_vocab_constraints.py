"""Every enum in app.domain.vocab.DB_CHECKS equals the CHECK value set in the migrated database,
and every `col in (...)` CHECK added by 006-009 is mapped (so new SQL values can't drift silently)."""
from app.domain.vocab import DB_CHECKS
from tests.sql_checks import live_check_values

# CHECKs owned by v1 (001-005) that B1 does not re-model. Keep this list explicit.
V1_ONLY = {("profiles", "sex"), ("profiles", "activity_level"), ("profiles", "diet_pref"), ("goals", "type"),
           ("foods", "diet"), ("reco_sessions", "kind"), ("reco_items", "tier"), ("meal_logs", "slot"),
           ("meal_logs", "location"), ("reminders", "kind"), ("reminders", "status")}


def test_enums_match_db(conn):
    bad = {}
    for (table, col), enum in DB_CHECKS.items():
        live = live_check_values(conn, table, col)
        if live != {e.value for e in enum}:
            bad[f"{table}.{col}"] = (sorted(live or []), sorted(e.value for e in enum))
    assert not bad, bad


def test_every_in_check_is_mapped(conn):
    rows = conn.execute(
        """select t.relname as tbl, pg_get_constraintdef(c.oid) as def
             from pg_constraint c join pg_class t on t.oid = c.conrelid
             join pg_namespace n on n.oid = t.relnamespace
            where n.nspname = 'public' and c.contype = 'c' and pg_get_constraintdef(c.oid) like '%%ANY (ARRAY[%%'""").fetchall()
    import re
    unmapped = []
    for r in rows:
        col = re.search(r"\(\(?(\w+)\s*=\s*ANY", r["def"]).group(1)
        if (r["tbl"], col) not in DB_CHECKS and (r["tbl"], col) not in V1_ONLY:
            unmapped.append(f"{r['tbl']}.{col}")
    assert not unmapped, unmapped
