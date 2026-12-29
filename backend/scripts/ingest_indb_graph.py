"""INDB → food graph (B2). Run AFTER the existing `scripts.ingest_indb` (which keeps owning
foods(source='indb') and food_ingredients; this script does not change its behaviour).

Steps (idempotent):
  1. classify   foods(source='indb') → role / family / cuisine (classification_v1.json) + source_id = 'indb'.
                Existing non-null values are kept (manual fixes survive); --reclassify overwrites.
  2. graph      food_ingredients → ingredients (one per normalised name) + food_ingredients.ingredient_id,
                and one recipes(origin='indb') per dish with recipe_ingredients linked to the raw lines.
  3. fct        ingredient composition from INDB's composition sheets (US_fct.xlsx / UK_fct.xlsx, and an
                IFCT-derived sheet if you have a licensed copy) → ingredient_nutrients, matched on
                food_ingredients.source_food_code. Column names are NOT guessed silently: run --inspect,
                then pass --map if the defaults below do not match the workbook.

  python -m scripts.ingest_indb_graph --dsn $DB                                  # steps 1+2
  python -m scripts.ingest_indb_graph --dsn $DB --fct US_fct.xlsx=indb_us_fct --fct UK_fct.xlsx=indb_uk_fct
  python -m scripts.ingest_indb_graph --inspect US_fct.xlsx                      # print sheets + headers
  ... --map code="Food Code" --map kcal="Energy (kcal)"                            # override column names

Retention factors (USDA_nrf.xlsx) cover vitamins/minerals; for our 8 nutrients only sodium has factors and
they are ~1.0, so B2 records no retention profile (documented in HANDOFF-B2).
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db.repos.food_graph import FoodGraphRepo  # noqa: E402
from app.services.nutrition.classify import classify  # noqa: E402
from app.services.nutrition.text import norm  # noqa: E402

# Candidate headers (case/space-insensitive). First present wins. Extend via --map.
COLUMNS = {
    "code": ["food_code", "code", "foodcode", "food code", "fdc_id", "ndb_no", "id"],
    "name": ["food_name", "name", "food name", "description", "food"],
    "kcal": ["energy_kcal", "enerc_kcal", "energy (kcal)", "kcal", "energy_kcal_100g", "energy"],
    "protein_g": ["protein_g", "protcnt", "protein (g)", "protein"],
    "carbs_g": ["carb_g", "carbohydrate_g", "choavldf", "carbohydrate (g)", "carbohydrate", "carbs_g"],
    "fat_g": ["fat_g", "fatce", "fat (g)", "total fat", "fat"],
    "fibre_g": ["fibre_g", "fiber_g", "fibtg", "fibre (g)", "fibre", "fiber"],
    "sugar_g": ["freesugar_g", "sugar_g", "sugars_g", "total sugars", "sugars"],
    "sodium_mg": ["sodium_mg", "na", "sodium (mg)", "sodium"],
    "sfa_g": ["sfa_g", "fasat", "saturated fat (g)", "saturated fat"],
    "sfa_mg": ["sfa_mg"],                                  # some sheets store SFA in mg → converted to g
}
REQUIRED = ("code", "kcal")


def _key(h) -> str:
    return " ".join(str(h or "").strip().lower().replace("_", " ").split())


def resolve_columns(headers: list[str], overrides: dict[str, str]) -> dict[str, int]:
    idx = {_key(h): i for i, h in enumerate(headers)}
    out = {}
    for field, cands in COLUMNS.items():
        if field in overrides:
            k = _key(overrides[field])
            if k not in idx:
                raise SystemExit(f"--map {field}={overrides[field]!r}: header not found. Headers: {headers}")
            out[field] = idx[k]
            continue
        for c in cands:
            if _key(c) in idx:
                out[field] = idx[_key(c)]
                break
    missing = [f for f in REQUIRED if f not in out]
    if missing:
        raise SystemExit(f"required columns {missing} not found. Headers: {headers}\n"
                         f"Run --inspect and pass --map {missing[0]}=\"<header>\".")
    return out


def read_sheet(path: Path, overrides: dict[str, str]) -> dict[str, dict]:
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = ws.iter_rows(values_only=True)
    headers = [str(h) if h is not None else "" for h in next(rows)]
    cols = resolve_columns(headers, overrides)
    out = {}
    for r in rows:
        code = r[cols["code"]]
        if code in (None, ""):
            continue
        per = {}
        for k in ("kcal", "protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g", "sodium_mg", "sfa_g"):
            v = r[cols[k]] if k in cols else None
            per[k] = float(v) if isinstance(v, (int, float)) else None
        if per["sfa_g"] is None and "sfa_mg" in cols and isinstance(r[cols["sfa_mg"]], (int, float)):
            per["sfa_g"] = float(r[cols["sfa_mg"]]) / 1000
        if per["kcal"] is None:
            continue
        out[str(code).strip()] = {"per_100g": per, "name": r[cols["name"]] if "name" in cols else None}
    return out


def step_classify(conn, reclassify: bool) -> int:
    repo = FoodGraphRepo(conn)
    src = repo.dataset_source("indb")["id"]
    n = 0
    for f in conn.execute("select id, name, category from public.foods where source = 'indb'").fetchall():
        c = classify(f["name"], f["category"])
        repo.set_food_class(f["id"], role=c.role, family=c.family, cuisine=c.cuisine or "indian",
                            source_id=src, overwrite=reclassify)
        n += 1
    return n


def step_graph(conn) -> dict:
    repo = FoodGraphRepo(conn)
    src = repo.dataset_source("indb")["id"]
    rows = conn.execute(
        """select fi.id, fi.food_id, fi.ingredient, fi.ingredient_norm, fi.grams, fi.source_food_code
             from public.food_ingredients fi join public.foods f on f.id = fi.food_id
            where f.source = 'indb' order by fi.food_id, fi.id""").fetchall()
    ing_ids: dict[str, int] = {}
    by_food = defaultdict(list)
    for r in rows:
        nn = norm(r["ingredient_norm"] or r["ingredient"])
        if not nn:
            continue
        if nn not in ing_ids:
            ing_ids[nn] = repo.upsert_ingredient(canonical_name=r["ingredient"], name_norm=nn)
        conn.execute("update public.food_ingredients set ingredient_id = %s where id = %s and ingredient_id is distinct from %s",
                     (ing_ids[nn], r["id"], ing_ids[nn]))
        if r["grams"] is not None and float(r["grams"]) > 0:
            by_food[r["food_id"]].append({"ingredient_id": ing_ids[nn], "raw_name": r["ingredient"],
                                          "grams_raw": float(r["grams"]), "food_ingredient_id": r["id"]})
    made = skipped = 0
    for food_id, lines in by_food.items():
        cur = repo.active_recipe(food_id)
        if cur and cur["origin"] == "indb" and sorted((l["food_ingredient_id"], float(l["grams_raw"])) for l in cur["lines"]) == \
                sorted((l["food_ingredient_id"], l["grams_raw"]) for l in lines):
            skipped += 1                                         # unchanged → no new version
            continue
        serving_g = conn.execute("select serving_g from public.foods where id = %s", (food_id,)).fetchone()["serving_g"]
        repo.save_recipe(food_id=food_id, origin="indb", lines=lines, serving_g=serving_g, confidence=0.85,
                         source_ids=[src])
        made += 1
    return {"ingredients": len(ing_ids), "recipes_new_or_changed": made, "recipes_unchanged": skipped,
            "dishes_without_gram_lines": conn.execute(
                """select count(*) as n from public.foods f where f.source='indb'
                    and not exists (select 1 from public.recipes r where r.food_id = f.id)""").fetchone()["n"]}


def step_fct(conn, sheets: list[tuple[Path, str]], overrides: dict[str, str]) -> dict:
    repo = FoodGraphRepo(conn)
    codes = conn.execute(
        """select distinct fi.source_food_code as code, fi.ingredient_id from public.food_ingredients fi
            where fi.ingredient_id is not null and fi.source_food_code is not null""").fetchall()
    stats = {}
    for path, source_code in sheets:
        src = repo.dataset_source(source_code)
        if not src:
            raise SystemExit(f"unknown nutrient_sources.code {source_code!r} (seeded in 007)")
        data = read_sheet(path, overrides)
        hit = 0
        for c in codes:
            d = data.get(str(c["code"]).strip())
            if d:
                repo.upsert_ingredient_nutrients(c["ingredient_id"], src["id"], d["per_100g"], source_code=str(c["code"]))
                hit += 1
        stats[path.name] = {"sheet_rows": len(data), "linked_ingredients": hit}
    stats["ingredients_without_composition"] = conn.execute(
        """select count(*) as n from public.ingredients i where exists
             (select 1 from public.food_ingredients fi where fi.ingredient_id = i.id)
           and not exists (select 1 from public.ingredient_nutrients n where n.ingredient_id = i.id)""").fetchone()["n"]
    return stats


def inspect(path: Path) -> None:
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    for name in wb.sheetnames:
        ws = wb[name]
        print(f"[{name}]", [c for c in next(ws.iter_rows(values_only=True))])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn")
    ap.add_argument("--fct", action="append", default=[], help="PATH=nutrient_sources.code, e.g. US_fct.xlsx=indb_us_fct")
    ap.add_argument("--map", action="append", default=[], help="field=Header override (field ∈ %s)" % list(COLUMNS))
    ap.add_argument("--reclassify", action="store_true")
    ap.add_argument("--inspect", type=Path)
    a = ap.parse_args()
    if a.inspect:
        inspect(a.inspect)
        return 0
    if not a.dsn:
        ap.error("--dsn required")
    overrides = dict(m.split("=", 1) for m in a.map)
    sheets = [(Path(x.split("=", 1)[0]), x.split("=", 1)[1]) for x in a.fct]
    with psycopg.connect(a.dsn, row_factory=dict_row) as conn:
        print("classified:", step_classify(conn, a.reclassify))
        print("graph:", step_graph(conn))
        if sheets:
            print("fct:", step_fct(conn, sheets, overrides))
        conn.commit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
