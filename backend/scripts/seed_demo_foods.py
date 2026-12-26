"""Load the labelled demo dishes (data/demo_foods.csv) into `foods` so every flow works before INDB is imported.
Values are BiteMe approximations and show in the app as "Demo value". Re-running updates rows in place.

  cd backend && python -m scripts.seed_demo_foods
"""
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.services.nutrition.text import normalise  # noqa: E402

ATTRIBUTION = "BiteMe.ai demo approximations (not INDB). Replace by running scripts.ingest_indb."
NUMERIC = ("serving_g", "kcal_100", "protein_100", "carbs_100", "fat_100", "fibre_100", "sugar_100", "sodium_100",
           "sfa_100")

UPSERT = (
    "insert into foods (source, source_code, name, name_norm, aliases, category, diet, tags, serving_g, serving_desc, "
    "kcal_100, protein_100, carbs_100, fat_100, fibre_100, sugar_100, sodium_100, sfa_100, attribution) values "
    "('demo', %(source_code)s, %(name)s, %(name_norm)s, %(aliases)s, %(category)s, %(diet)s, %(tags)s, %(serving_g)s, "
    "%(serving_desc)s, %(kcal_100)s, %(protein_100)s, %(carbs_100)s, %(fat_100)s, %(fibre_100)s, %(sugar_100)s, "
    "%(sodium_100)s, %(sfa_100)s, %(attribution)s) "
    "on conflict (source, source_code) do update set name=excluded.name, name_norm=excluded.name_norm, "
    "aliases=excluded.aliases, category=excluded.category, diet=excluded.diet, tags=excluded.tags, "
    "serving_g=excluded.serving_g, serving_desc=excluded.serving_desc, kcal_100=excluded.kcal_100, "
    "protein_100=excluded.protein_100, carbs_100=excluded.carbs_100, fat_100=excluded.fat_100, "
    "fibre_100=excluded.fibre_100, sugar_100=excluded.sugar_100, sodium_100=excluded.sodium_100, "
    "sfa_100=excluded.sfa_100, attribution=excluded.attribution")


def load_rows(path: Path = ROOT / "data" / "demo_foods.csv") -> list[dict]:
    out = []
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            name_norm = normalise(r["name"])
            aliases = sorted({a for a in (normalise(x) for x in r["aliases"].split("|")) if a and a != name_norm})
            out.append({"source_code": "demo-" + name_norm.replace(" ", "-"), "name": r["name"], "name_norm": name_norm,
                        "aliases": aliases, "category": r["category"] or None, "diet": r["diet"] or None,
                        "tags": r["tags"].split(), "serving_desc": r["serving_desc"] or None,
                        "attribution": ATTRIBUTION, **{k: float(r[k]) for k in NUMERIC}})
    return out


def main() -> None:
    url = get_settings().database_url
    if not url:
        sys.exit("DATABASE_URL is not set (backend/.env).")
    rows = load_rows()
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.executemany(UPSERT, rows)
    print(f"Loaded {len(rows)} demo dishes (shown as 'Demo value'). Next: python -m scripts.ingest_indb --dir ../INDB")


if __name__ == "__main__":
    main()
