"""Backfill dish classification (role, family, cuisine, course) on `foods` with app.services.nutrition.classify.

The INDB and USDA ingests classify as they import; this covers everything else (demo seed rows, user and estimate
rows from v1) and re-applies the rules after FAMILY_RULES / CUISINE_RULES change (CONTRACTS §11).

  python -m scripts.classify_foods            # rows without a family
  python -m scripts.classify_foods --all      # every row (rules changed); then re-run scripts.seed_nutrition_rules
  add --dry-run to print the changes only

With --all, a row whose name matches no rule keeps its current classification: USDA rows were classified at import
with their WWEIA food category as a fallback, which is not stored on `foods`.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.services.nutrition.classify import classify  # noqa: E402

FIELDS = ("role", "family", "cuisine", "course")


def plan(rows: list[tuple], reclassify_all: bool) -> list[tuple]:
    """rows: (id, name, source, role, family, cuisine, course) -> updates (role, family, cuisine, course, id)."""
    updates = []
    for food_id, name, source, *current in rows:
        c = classify(name, source=source)
        new = (c.role, c.family, c.cuisine, c.course)
        if reclassify_all and c.family == "other" and current[1] is not None:
            continue
        if tuple(current) != new:
            updates.append((*new, food_id))
    return updates


def main(a: argparse.Namespace) -> None:
    url = get_settings().database_url
    if not url:
        sys.exit("DATABASE_URL is not set in backend/.env")
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.execute("select id, name, source, role, family, cuisine, course from foods"
                    + ("" if a.all else " where family is null"))
        rows = cur.fetchall()
        updates = plan(rows, a.all)
        print(f"{len(rows)} foods checked, {len(updates)} to update; families: "
              f"{Counter(u[1] for u in updates).most_common(10)}")
        if a.dry_run:
            for u in updates[:20]:
                print("  ", u[-1], dict(zip(FIELDS, u[:4])))
            conn.rollback()
            return
        cur.executemany("update foods set role=%s, family=%s, cuisine=%s, course=%s, updated_at=now() where id=%s",
                        updates)
    print("Done." + (" Re-run python -m scripts.seed_nutrition_rules (class priors depend on families)." if a.all else ""))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="python -m scripts.classify_foods")
    ap.add_argument("--all", action="store_true", help="reclassify every food, not only unclassified rows")
    ap.add_argument("--dry-run", action="store_true")
    main(ap.parse_args())
