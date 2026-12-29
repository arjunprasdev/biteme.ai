"""Apply BiteMe migrations to a database twice and assert the B1 schema contract.

Usage:
  python -m scripts.verify_migrations --dsn postgresql://...            # Supabase branch / local supabase
  python -m scripts.verify_migrations --dsn ... --with-shim --v1-dir tests/db/v1_baseline   # plain Postgres

Order: [shim] -> v1 (001-005, from --v1-dir or supabase/migrations) -> 006-009, then the same again.
Exits non-zero on the first failed assertion. Never run against production.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[2]          # repo root (backend/..)
MIG = ROOT / "supabase" / "migrations"
SHIM = Path(__file__).resolve().parents[1] / "tests" / "db" / "supabase_shim.sql"

EXPECTED_TABLES = [
    # v1
    "profiles", "goals", "foods", "food_ingredients", "menu_scans", "menu_items", "reco_sessions",
    "reco_items", "push_subscriptions", "habit_events", "meal_logs", "meal_log_items", "habit_profiles",
    "reminders",
    # 006
    "ai_tasks", "ai_task_steps", "ai_task_events", "outbox", "action_log", "conversation_state",
    "interaction_log", "user_memory",
    # 007
    "nutrient_sources", "ingredients", "ingredient_nutrients", "recipes", "recipe_ingredients", "products",
    "nutrition_resolutions", "food_embeddings", "meal_templates", "trusted_domains", "nutrition_rules",
    # 008
    "user_locations", "preference_stats", "home_picks_cache", "eval_runs",
    # 010 (B5)
    "menu_extract_cache",
    # 011 (B6)
    "resolution_watchers", "research_submissions",
    # 012 (B9)
    "rate_limit_counters", "ai_usage",
]
EXPECTED_INDEXES = ["food_embeddings_gemma2_hnsw", "nutrient_sources_web_url", "ai_tasks_idem",
                    "user_memory_active_key", "outbox_due",
                    "ai_task_events_created", "conversation_state_expires", "ai_usage_created"]


def migration_files(v1_dir: Path | None) -> list[Path]:
    files = sorted(MIG.glob("0*.sql"))
    if v1_dir:
        files = sorted(v1_dir.glob("00[1-5]_*.sql")) + [f for f in files if f.name >= "006"]
    return files


_TRGM_IDX = re.compile(r"using gin \((\w+) gin_trgm_ops\)", re.I)


def harness_sql(sql: str) -> str:
    """Plain-Postgres harness only: pgserver ships without contrib/pg_trgm, so trigram GIN indexes
    become btree indexes on the same column. Supabase has pg_trgm; real runs never rewrite."""
    sql = re.sub(r"create extension if not exists pg_trgm;", "-- pg_trgm skipped (harness)", sql, flags=re.I)
    return _TRGM_IDX.sub(r"using btree (\1)", sql)


def apply(conn, files: list[Path], shim: bool = False) -> None:
    for f in files:
        try:
            sql = f.read_text()
            conn.execute(harness_sql(sql) if shim else sql)
        except Exception as e:  # noqa: BLE001
            raise SystemExit(f"FAILED applying {f.name}: {e}") from e
    conn.commit()


def check(conn) -> list[str]:
    fails = []
    have = {r[0] for r in conn.execute(
        "select table_name from information_schema.tables where table_schema='public'")}
    fails += [f"missing table {t}" for t in EXPECTED_TABLES if t not in have]
    idx = {r[0] for r in conn.execute("select indexname from pg_indexes where schemaname='public'")}
    fails += [f"missing index {i}" for i in EXPECTED_INDEXES if i not in idx]
    # every enum in app.domain.vocab.DB_CHECKS must equal the live CHECK value set
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.domain.vocab import DB_CHECKS
    from tests.sql_checks import live_check_values
    for (table, col), enum in DB_CHECKS.items():
        live = live_check_values(conn, table, col)
        want = {e.value for e in enum}
        if live is None:
            fails.append(f"no CHECK found for {table}.{col}")
        elif live != want:
            fails.append(f"{table}.{col}: db={sorted(live)} enum={sorted(want)}")
    # RLS on for every user-owned table
    rls = dict(conn.execute("select relname, relrowsecurity from pg_class c join pg_namespace n "
                            "on n.oid=c.relnamespace where n.nspname='public' and relkind='r'").fetchall())
    fails += [f"RLS off on {t}" for t in EXPECTED_TABLES if t in rls and not rls[t]]
    seeds = conn.execute("select count(*) from public.nutrient_sources where kind='dataset'").fetchone()[0]
    if seeds < 2:
        fails.append(f"expected >=2 seeded dataset sources (INDB, USDA), got {seeds}")
    return fails


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    ap.add_argument("--with-shim", action="store_true", help="create Supabase stand-ins (plain Postgres only)")
    ap.add_argument("--v1-dir", type=Path, help="directory holding 001-005 if not in supabase/migrations")
    a = ap.parse_args()
    files = migration_files(a.v1_dir)
    with psycopg.connect(a.dsn) as conn:
        if a.with_shim:
            conn.execute(SHIM.read_text()); conn.commit()
        for run in (1, 2):
            apply(conn, files, a.with_shim)
            print(f"run {run}: applied {', '.join(f.name for f in files)}")
        fails = check(conn)
    for f in fails:
        print("FAIL", f)
    print("OK" if not fails else f"{len(fails)} failure(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
