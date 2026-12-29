"""Load USDA FoodData Central bulk CSVs into the food graph (B2).

Download the CSV bundles from https://fdc.nal.usda.gov/download-datasets (Foundation, SR Legacy, FNDDS,
optionally Branded) and unzip them into one directory per bundle — or all into one directory; files are
read by name. Licence status of the seeded USDA sources stays 'pending' until verified (ARCHITECTURE §12).

  python -m scripts.ingest_usda --dsn $DB --dir data/fdc/foundation --dir data/fdc/sr_legacy --dir data/fdc/fndds
  python -m scripts.ingest_usda --dsn $DB --dir data/fdc/branded --branded --limit 50000   # optional, large

What goes where
  foundation_food / sr_legacy_food → ingredients + ingredient_nutrients (source usda_foundation / usda_sr_legacy)
  survey_fndds_food                → foods(source='usda') with per-100 g + first portion as serving,
                                     recipes(origin='fndds') + recipe_ingredients from input_food.csv
  branded_food (opt-in)            → products (barcode = gtin_upc), source usda_branded
Idempotent: upserts by natural keys (fdc_id / name_norm / barcode).
"""
from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db.repos.food_graph import FoodGraphRepo  # noqa: E402
from app.services.nutrition.classify import classify  # noqa: E402
from app.services.nutrition.text import norm  # noqa: E402

csv.field_size_limit(10**9)

# FDC nutrient ids → our keys (units: kcal, g, g, g, g, g, mg, g — same as FDC for these ids).
NUTRIENT_IDS = {1008: "kcal", 1003: "protein_g", 1005: "carbs_g", 1004: "fat_g", 1079: "fibre_g",
                2000: "sugar_g", 1093: "sodium_mg", 1258: "sfa_g"}
ENERGY_FALLBACK = (2047, 2048)          # Atwater general / specific (Foundation foods often lack 1008)
SUGAR_FALLBACK = (1063,)                # sugars, total NLEA
DATASETS = {"foundation_food": "usda_foundation", "sr_legacy_food": "usda_sr_legacy",
            "survey_fndds_food": "usda_fndds", "branded_food": "usda_branded"}
REQUIRED = {"food.csv": {"fdc_id", "data_type", "description"},
            "food_nutrient.csv": {"fdc_id", "nutrient_id", "amount"}}


def read(path: Path):
    with path.open(newline="", encoding="utf-8-sig") as fh:
        r = csv.DictReader(fh)
        missing = REQUIRED.get(path.name, set()) - set(r.fieldnames or [])
        if missing:
            raise SystemExit(f"{path}: missing columns {sorted(missing)} — not an FDC CSV export?")
        yield from r


def find(dirs: list[Path], name: str) -> list[Path]:
    return [d / name for d in dirs if (d / name).exists()]


def load_foods(dirs, data_types: set[str], limit: int | None) -> dict[str, dict]:
    foods = {}
    for p in find(dirs, "food.csv"):
        for row in read(p):
            if row["data_type"] in data_types:
                foods[row["fdc_id"]] = row
                if limit and len(foods) >= limit:
                    return foods
    return foods


def load_nutrients(dirs, fdc_ids: set[str]) -> dict[str, dict]:
    raw: dict[str, dict[int, float]] = defaultdict(dict)
    wanted = set(NUTRIENT_IDS) | set(ENERGY_FALLBACK) | set(SUGAR_FALLBACK)
    for p in find(dirs, "food_nutrient.csv"):
        for row in read(p):
            if row["fdc_id"] in fdc_ids:
                nid = int(float(row["nutrient_id"]))
                if nid in wanted and row["amount"] not in ("", None):
                    raw[row["fdc_id"]][nid] = float(row["amount"])
    out = {}
    for fid, d in raw.items():
        v = {key: d.get(nid) for nid, key in NUTRIENT_IDS.items()}
        if v["kcal"] is None:
            v["kcal"] = next((d[i] for i in ENERGY_FALLBACK if i in d), None)
        if v["sugar_g"] is None:
            v["sugar_g"] = next((d[i] for i in SUGAR_FALLBACK if i in d), None)
        out[fid] = v
    return out


def ingest_ingredients(conn, dirs, limit=None) -> dict[str, int]:
    """Foundation + SR Legacy → ingredients. Returns fdc_id → ingredient_id (used by FNDDS input foods)."""
    repo = FoodGraphRepo(conn)
    foods = load_foods(dirs, {"foundation_food", "sr_legacy_food"}, limit)
    nut = load_nutrients(dirs, set(foods))
    src = {code: repo.dataset_source(code)["id"] for code in ("usda_foundation", "usda_sr_legacy")}
    fdc_to_ing = {}
    for fid, f in foods.items():
        n = nut.get(fid)
        if not n or n.get("kcal") is None:
            continue
        ing = repo.upsert_ingredient(canonical_name=f["description"], name_norm=norm(f["description"]),
                                     food_group=f.get("food_category_id") or None)
        repo.upsert_ingredient_nutrients(ing, src[DATASETS[f["data_type"]]], n, source_code=fid)
        fdc_to_ing[fid] = ing
    return fdc_to_ing


def ingest_fndds(conn, dirs, fdc_to_ing: dict[str, int], limit=None) -> dict:
    repo = FoodGraphRepo(conn)
    foods = load_foods(dirs, {"survey_fndds_food"}, limit)
    nut = load_nutrients(dirs, set(foods))
    src_id = repo.dataset_source("usda_fndds")["id"]
    portions: dict[str, dict] = {}
    for p in find(dirs, "food_portion.csv"):
        for row in read(p):
            if row["fdc_id"] in foods and row.get("gram_weight"):
                cur = portions.get(row["fdc_id"])
                if cur is None or int(row.get("seq_num") or 99) < int(cur.get("seq_num") or 99):
                    portions[row["fdc_id"]] = row
    inputs: dict[str, list] = defaultdict(list)
    for p in find(dirs, "input_food.csv"):
        for row in read(p):
            if row["fdc_id"] in foods:
                inputs[row["fdc_id"]].append(row)
    stats = defaultdict(int)
    for fid, f in foods.items():
        n = nut.get(fid) or {}
        if n.get("kcal") is None:
            stats["skipped_no_energy"] += 1
            continue
        por = portions.get(fid)
        sg = float(por["gram_weight"]) if por else None
        sdesc = (por.get("portion_description") or por.get("modifier")) if por else None
        per_serv = {k: (round(v * sg / 100, 2) if v is not None and sg else None) for k, v in n.items()}
        cls = classify(f["description"])
        food = conn.execute(
            """insert into public.foods (source, source_code, name, name_norm, category, serving_g, serving_desc,
                   kcal_100, protein_100, carbs_100, fat_100, fibre_100, sugar_100, sodium_100, sfa_100,
                   kcal_serving, protein_serving, carbs_serving, fat_serving, fibre_serving, sugar_serving,
                   sodium_serving, sfa_serving, nutrients_per_100g, nutrients_per_serving, dataset_source, source_url,
                   attribution, source_id, role, family, cuisine)
               values ('usda', %(code)s, %(name)s, %(nn)s, %(cat)s, %(sg)s, %(sd)s,
                   %(kcal)s, %(protein_g)s, %(carbs_g)s, %(fat_g)s, %(fibre_g)s, %(sugar_g)s, %(sodium_mg)s, %(sfa_g)s,
                   %(s_kcal)s, %(s_protein_g)s, %(s_carbs_g)s, %(s_fat_g)s, %(s_fibre_g)s, %(s_sugar_g)s,
                   %(s_sodium_mg)s, %(s_sfa_g)s, %(p100)s, %(pserv)s, 'USDA FNDDS', 'https://fdc.nal.usda.gov/',
                   'USDA FoodData Central', %(src)s, %(role)s, %(fam)s, %(cui)s)
               on conflict (source, source_code) do update set name = excluded.name, name_norm = excluded.name_norm,
                   serving_g = excluded.serving_g, serving_desc = excluded.serving_desc,
                   kcal_100 = excluded.kcal_100, protein_100 = excluded.protein_100, carbs_100 = excluded.carbs_100,
                   fat_100 = excluded.fat_100, fibre_100 = excluded.fibre_100, sugar_100 = excluded.sugar_100,
                   sodium_100 = excluded.sodium_100, sfa_100 = excluded.sfa_100,
                   kcal_serving = excluded.kcal_serving, protein_serving = excluded.protein_serving,
                   carbs_serving = excluded.carbs_serving, fat_serving = excluded.fat_serving,
                   fibre_serving = excluded.fibre_serving, sugar_serving = excluded.sugar_serving,
                   sodium_serving = excluded.sodium_serving, sfa_serving = excluded.sfa_serving,
                   nutrients_per_100g = excluded.nutrients_per_100g, nutrients_per_serving = excluded.nutrients_per_serving,
                   source_id = excluded.source_id, role = coalesce(foods.role, excluded.role),
                   family = coalesce(foods.family, excluded.family), cuisine = coalesce(foods.cuisine, excluded.cuisine),
                   updated_at = now()
               returning id""",
            {"code": fid, "name": f["description"], "nn": norm(f["description"]), "cat": f.get("food_category_id"),
             "sg": sg, "sd": sdesc, **n, **{f"s_{k}": v for k, v in per_serv.items()}, "p100": Jsonb(n),
             "pserv": Jsonb(per_serv), "src": src_id, "role": cls.role, "fam": cls.family,
             "cui": cls.cuisine or "global"}).fetchone()["id"]
        stats["foods"] += 1
        lines = []
        for row in sorted(inputs.get(fid, []), key=lambda r: int(r.get("seq_num") or 0)):
            g = float(row["gram_weight"]) if row.get("gram_weight") else None
            name = row.get("sr_description") or row.get("ingredient_description") or ""
            if not g or not name:
                continue
            ing = fdc_to_ing.get(row.get("fdc_id_of_input_food") or "") or \
                repo.upsert_ingredient(canonical_name=name, name_norm=norm(name))
            lines.append({"ingredient_id": ing, "raw_name": name, "grams_raw": g,
                          "mapping_confidence": 1.0 if row.get("fdc_id_of_input_food") in fdc_to_ing else 0.8})
        if lines:
            repo.save_recipe(food_id=food, origin="fndds", lines=lines, serving_g=sg, confidence=0.8,
                             source_ids=[src_id])
            stats["recipes"] += 1
    return dict(stats)


def ingest_branded(conn, dirs, limit=None) -> int:
    foods = load_foods(dirs, {"branded_food"}, limit)
    meta = {}
    for p in find(dirs, "branded_food.csv"):
        for row in read(p):
            if row["fdc_id"] in foods:
                meta[row["fdc_id"]] = row
    nut = load_nutrients(dirs, set(foods))
    src_id = FoodGraphRepo(conn).dataset_source("usda_branded")["id"]
    n_ok = 0
    for fid, f in foods.items():
        m, n = meta.get(fid, {}), nut.get(fid)
        if not n or n.get("kcal") is None or not (m.get("gtin_upc") or "").strip():
            continue                                   # barcode is the idempotency key; skip rows without one
        sg = float(m["serving_size"]) if m.get("serving_size") and (m.get("serving_size_unit") or "").lower() in ("g", "grm", "ml", "mlt") else None
        per_serv = {k: (round(v * sg / 100, 2) if v is not None and sg else None) for k, v in n.items()} if sg else {}
        brand = m.get("brand_name") or m.get("brand_owner")
        conn.execute(
            """insert into public.products (brand, name, name_norm, barcode, serving_desc, serving_g, per_serving,
                                            per_100g, source_id, source_code, region_key)
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'US')
               on conflict (barcode) do update set name = excluded.name, name_norm = excluded.name_norm,
                   per_serving = excluded.per_serving, per_100g = excluded.per_100g, serving_g = excluded.serving_g""",
            (brand, f["description"], norm(f["description"]), m.get("gtin_upc"), m.get("household_serving_fulltext"),
             sg, Jsonb(per_serv), Jsonb(n), src_id, fid))
        n_ok += 1
    return n_ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    ap.add_argument("--dir", action="append", type=Path, required=True)
    ap.add_argument("--branded", action="store_true")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    with psycopg.connect(a.dsn, row_factory=dict_row) as conn:
        if a.branded:
            print("branded products:", ingest_branded(conn, a.dir, a.limit))
        else:
            ing = ingest_ingredients(conn, a.dir, a.limit)
            print("ingredients:", len(ing))
            print("fndds:", ingest_fndds(conn, a.dir, ing, a.limit))
        conn.commit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
