"""Seed nutrition_rules (v1) and meal_templates (ARCHITECTURE-v3.1 §3.3, CONTRACTS §11).

  * portion_standards, yield_factors, combo_rules, estimate: from data/nutrition_rules_v1.json (hand-set measures).
  * class_priors, density_bounds: DERIVED from the dataset dishes already in `foods` (INDB + USDA FNDDS) — the
    per-family median per 100 g of each core nutrient (n >= estimate.min_family_support), plus an all-dishes prior;
    bounds are [0.8 x p5, 1.2 x p95] kcal/100 g per family. No nutrient value is typed by hand.
  * meal_templates: from data/meal_templates.json (roles/families checked against app.services.nutrition.classify).

Run after the ingests (python -m scripts.ingest_indb, python -m scripts.ingest_usda); re-run whenever the dish
tables change. Idempotent: rewrites the given --version of every key and makes it the active one.
  python -m scripts.seed_nutrition_rules [--version 1] [--dry-run]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.domain.models import NUTRIENTS  # noqa: E402
from app.services.nutrition.classify import CATEGORY_RULES, FAMILY_RULES  # noqa: E402

RULES_JSON = ROOT / "data" / "nutrition_rules_v1.json"
TEMPLATES_JSON = ROOT / "data" / "meal_templates.json"
HAND_SET_KEYS = ("portion_standards", "yield_factors", "combo_rules", "estimate")
COLUMN = {"kcal": "kcal_100", "protein_g": "protein_100", "carbs_g": "carbs_100", "fat_g": "fat_100",
          "fibre_g": "fibre_100", "sugar_g": "sugar_100", "sodium_mg": "sodium_100", "sfa_g": "sfa_100"}
DATASET_SOURCES = ("indb", "usda")
# Beverages, condiments and plain ingredients would drag the all-dishes prior away from what an unknown dish is.
PRIOR_EXCLUDED_ROLES = ("beverage", "condiment", "ingredient")

_MEDIANS = ", ".join(f"percentile_cont(0.5) within group (order by {col}) as {key}" for key, col in COLUMN.items())
_KCAL_PCT = ("percentile_cont(0.05) within group (order by kcal_100) as kcal_p5, "
             "percentile_cont(0.95) within group (order by kcal_100) as kcal_p95")
FAMILY_SQL = (f"select family, count(*) as n, {_MEDIANS}, {_KCAL_PCT} from foods "
              "where source = any(%(sources)s) and kcal_100 is not null and family is not null group by family")
ALL_SQL = (f"select 'all' as family, count(*) as n, {_MEDIANS}, {_KCAL_PCT} from foods "
           "where source = any(%(sources)s) and kcal_100 is not null and (role is null or role <> all(%(excluded)s))")


def prior_entry(row: dict) -> dict:
    per = {k: round(float(row[k]), 3) for k in COLUMN if row.get(k) is not None}
    return {"per_100g": per, "n": int(row["n"])}


def derive(by_family: list[dict], overall: dict | None, min_n: int, fallback: list[float]) -> tuple[dict, dict]:
    stamp = {"derived_from": [f"foods.source in {list(DATASET_SOURCES)}"],
             "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
             "method": "median per 100 g by family (n >= min_family_support); bounds 0.8*p5 .. 1.2*p95 kcal"}
    priors = {"by_family": {r["family"]: prior_entry(r) for r in by_family if int(r["n"]) >= min_n}, **stamp}
    if overall:
        priors["all"] = prior_entry(overall)
    bounds = {"by_family": {r["family"]: [round(0.8 * float(r["kcal_p5"]), 1), round(1.2 * float(r["kcal_p95"]), 1)]
                            for r in by_family if int(r["n"]) >= min_n},
              "fallback": fallback, **stamp}
    return priors, bounds


def check_templates(templates: list[dict]) -> list[str]:
    from typing import get_args

    from app.domain.models import DishRole
    roles = set(get_args(DishRole))
    families = {f for _, f, _ in FAMILY_RULES} | {f for _, f, _ in CATEGORY_RULES}
    problems = []
    for t in templates:
        for slot in t["slots"]:
            if slot.get("role") not in roles:
                problems.append(f"{t['name']}: unknown role {slot.get('role')!r}")
            if slot.get("family") and slot["family"] not in families:
                problems.append(f"{t['name']}: unknown family {slot['family']!r}")
    return problems


async def main(a: argparse.Namespace) -> None:
    rules = json.loads(RULES_JSON.read_text(encoding="utf-8"))
    templates = json.loads(TEMPLATES_JSON.read_text(encoding="utf-8"))["templates"]
    version = a.version or int(rules["version"])
    problems = check_templates(templates)
    if problems:
        sys.exit("meal_templates.json: " + "; ".join(problems))
    assert set(COLUMN) == set(NUTRIENTS), "COLUMN must cover every core nutrient"

    from app.db.pool import close_pool, open_pool
    from app.db.repos import build_repos
    pool = await open_pool()
    try:
        repos = build_repos(pool)
        min_n = int(rules["estimate"].get("min_family_support", 5))
        params = {"sources": list(DATASET_SOURCES), "excluded": list(PRIOR_EXCLUDED_ROLES)}
        by_family = await repos.foods.all(FAMILY_SQL, params)
        overall = await repos.foods.one(ALL_SQL, params)
        if not by_family or not overall or not overall["n"]:
            sys.exit("No INDB/USDA dishes in `foods`: run scripts.ingest_indb / scripts.ingest_usda first")
        priors, bounds = derive(by_family, overall, min_n, rules["density_bounds"]["fallback"])
        print(f"class priors: {len(priors['by_family'])} families (n >= {min_n}) + all ({overall['n']} dishes, "
              f"median {priors['all']['per_100g'].get('kcal')} kcal/100 g)")
        for fam, entry in sorted(priors["by_family"].items(), key=lambda kv: -kv[1]["n"])[:12]:
            print(f"  {fam:14} n={entry['n']:5}  kcal/100g={entry['per_100g'].get('kcal')}  "
                  f"bounds={bounds['by_family'][fam]}")
        if a.dry_run:
            print(f"dry run: would write version {version} of {[*HAND_SET_KEYS, 'class_priors', 'density_bounds']} "
                  f"and {len(templates)} meal templates")
            return
        async with repos.food_graph.transaction() as conn:
            for key in HAND_SET_KEYS:
                await repos.food_graph.set_rule(key, version, rules[key], conn=conn)
            await repos.food_graph.set_rule("class_priors", version, priors, conn=conn)
            await repos.food_graph.set_rule("density_bounds", version, bounds, conn=conn)
            for t in templates:
                await repos.food_graph.upsert_meal_template(t["name"], t["slots"], cuisine=t.get("cuisine"),
                                                            slot_of_day=t.get("slot_of_day", ()),
                                                            region_states=t.get("region_states", ()), conn=conn)
        active = await repos.food_graph.active_rules()
        print(f"active rules: {sorted((k, v['version']) for k, v in active.items())}; {len(templates)} meal templates")
    finally:
        await close_pool()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="python -m scripts.seed_nutrition_rules")
    ap.add_argument("--version", type=int, default=None, help="rule version to write (default: the JSON's version)")
    ap.add_argument("--dry-run", action="store_true")
    asyncio.run(main(ap.parse_args()))
