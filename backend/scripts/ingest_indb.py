"""Import the Indian Nutrient Databank (INDB) into `foods`.

Source: https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-  (credit: Vijayakumar A, Dubasi HB,
Awasthi A, Jaacks LM. Development of an Indian Food Composition Database. Curr Dev Nutr. 2024).
Licence: published as "open-access"; no explicit data licence found -> confirm product use with Anuvaad.

Usage (from backend/)
  git clone https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-.git ../INDB
  python -m scripts.ingest_indb --dir ../INDB --inspect          # 1) print every sheet + header
  python -m scripts.ingest_indb --dir ../INDB --dry-run          # 2) show the mapping + sample rows, no writes
  python -m scripts.ingest_indb --dir ../INDB                    # 3) import (auto-maps headers, upserts)
  python -m scripts.ingest_indb --dir ../INDB --map kcal_100="energy_kcal"   # override a field mapping
  python -m scripts.ingest_indb --dir ../INDB --states "Tamil Nadu,Karnataka" # only if a state column exists

Column mapping follows INDB_Excel_Column_Mapping.xlsx (headers there are provisional, so we match flexibly).
"""
import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.services.nutrition.text import derive_tags, normalise  # noqa: E402

ATTRIBUTION = ("Indian Nutrient Databank (INDB), Anuvaad Solutions / Vijayakumar et al., Curr Dev Nutr 2024; "
               "built on ICMR-NIN IFCT 2017/2004, UK CoFID and USDA FDC (as published by INDB)")

# target field -> candidate normalized headers with a unit scale (first match wins)
FIELDS: dict[str, list[tuple[str, float]]] = {
    "code": [("food_code", 1), ("recipe_code", 1), ("code", 1), ("recipe_id", 1)],
    "name": [("food_name", 1), ("recipe_name", 1), ("name", 1), ("common_recipe_name", 1)],
    "kcal_100": [("energy_kcal", 1), ("energy_kcal_100g", 1), ("kcal", 1), ("calories_kcal", 1)],
    "protein_100": [("protein_g", 1), ("protein", 1)],
    "carbs_100": [("carb_g", 1), ("carbohydrates_g", 1), ("carbohydrate_g", 1), ("carbs_g", 1)],
    "fat_100": [("fat_g", 1), ("total_fat_g", 1), ("fat", 1)],
    "fibre_100": [("fibre_g", 1), ("fiber_g", 1), ("dietary_fibre_g", 1)],
    "sugar_100": [("freesugar_g", 1), ("free_sugar_g", 1), ("sugar_g", 1), ("total_sugars_g", 1)],
    "sodium_100": [("sodium_mg", 1), ("sodium", 1)],
    "sfa_100": [("sfa_g", 1), ("saturated_fat_g", 1), ("sfa_mg", 0.001)],
    "kcal_serving": [("unit_serving_energy_kcal", 1), ("serving_energy_kcal", 1), ("energy_kcal_serving", 1)],
    "serving_desc": [("servings_unit", 1), ("serving_unit", 1), ("serving_size", 1), ("serving", 1)],
    "category": [("food_group", 1), ("recipe_category", 1), ("category", 1), ("group", 1)],
    "state": [("state", 1), ("states", 1), ("region", 1), ("origin_state", 1), ("cuisine_region", 1)],
}
REQUIRED = ("code", "name", "kcal_100")
NUTRIENTS = ("kcal_100", "protein_100", "carbs_100", "fat_100", "fibre_100", "sugar_100", "sodium_100", "sfa_100")
NONVEG = re.compile(r"chicken|mutton|fish|prawn|shrimp|crab|meat|lamb|beef|pork|keema|liver|goat", re.I)
EGG = re.compile(r"\beggs?\b", re.I)  # not "eggplant"

UPSERT = (
    "insert into foods (source, source_code, name, name_norm, aliases, category, region_states, diet, tags, "
    "serving_g, serving_desc, kcal_100, protein_100, carbs_100, fat_100, fibre_100, sugar_100, sodium_100, sfa_100, "
    "attribution) values ('indb', %(code)s, %(name)s, %(name_norm)s, %(aliases)s, %(category)s, %(region_states)s, "
    "%(diet)s, %(tags)s, %(serving_g)s, %(serving_desc)s, %(kcal_100)s, %(protein_100)s, %(carbs_100)s, %(fat_100)s, "
    "%(fibre_100)s, %(sugar_100)s, %(sodium_100)s, %(sfa_100)s, %(attribution)s) "
    "on conflict (source, source_code) do update set name=excluded.name, name_norm=excluded.name_norm, "
    # keep aliases added later by generate_aliases
    "aliases=array(select distinct unnest(foods.aliases || excluded.aliases)), category=excluded.category, "
    "region_states=excluded.region_states, diet=excluded.diet, tags=excluded.tags, serving_g=excluded.serving_g, "
    "serving_desc=excluded.serving_desc, kcal_100=excluded.kcal_100, protein_100=excluded.protein_100, "
    "carbs_100=excluded.carbs_100, fat_100=excluded.fat_100, fibre_100=excluded.fibre_100, "
    "sugar_100=excluded.sugar_100, sodium_100=excluded.sodium_100, sfa_100=excluded.sfa_100, "
    "attribution=excluded.attribution")


def h(x) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(x or "").strip().lower()).strip("_")


def read_sheet(path: str) -> tuple[list[str], list[list]]:
    wb = load_workbook(path, read_only=True, data_only=True)
    rows = list(wb[wb.sheetnames[0]].iter_rows(values_only=True))
    if not rows:
        return [], []
    return [h(c) for c in rows[0]], [list(r) for r in rows[1:] if any(v is not None for v in r)]


def find(headers: list[str], field: str, overrides: dict) -> tuple[int, float] | None:
    if field in overrides:
        t = h(overrides[field])
        return (headers.index(t), 1.0) if t in headers else None
    for cand, scale in FIELDS[field]:
        if cand in headers:
            return headers.index(cand), scale
    return None


def num(v) -> float | None:
    try:
        f = float(v)
        return None if f != f else f
    except (TypeError, ValueError):
        return None


def inspect(d: str) -> None:
    for f in sorted(os.listdir(d)):
        if f.endswith(".xlsx"):
            wb = load_workbook(os.path.join(d, f), read_only=True)
            for sn in wb.sheetnames:
                rows = list(wb[sn].iter_rows(values_only=True, max_row=2))
                print(f"\n== {f} / {sn}\n  headers: {[h(c) for c in rows[0]] if rows else []}")
                if len(rows) > 1:
                    print(f"  first row: {rows[1][:12]}")


def _code_col(headers: list[str]) -> int | None:
    return next((headers.index(c) for c in ("recipe_code", "food_code", "code") if c in headers), None)


def load_ingredients(d: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    p = os.path.join(d, "recipes.xlsx")
    if os.path.exists(p):
        hs, rows = read_sheet(p)
        ci = _code_col(hs)
        ni = next((i for i, c in enumerate(hs) if "ingredient" in c and "name" in c), None)
        if ci is not None and ni is not None:
            for r in rows:
                out.setdefault(str(r[ci]).strip(), []).append(str(r[ni] or "").strip())
    return out


def load_alt_names(d: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    p = os.path.join(d, "recipes_names.xlsx")
    if os.path.exists(p):
        hs, rows = read_sheet(p)
        ci = _code_col(hs)
        cols = [i for i, c in enumerate(hs) if "name" in c and i != ci]
        if ci is not None:
            for r in rows:
                for i in cols:
                    for part in re.split(r"[,/;]| or ", str(r[i] or "")):
                        if part.strip():
                            out.setdefault(str(r[ci]).strip(), set()).add(part.strip())
    return out


def build_rows(d: str, overrides: dict, states: list[str]) -> list[dict]:
    headers, rows = read_sheet(os.path.join(d, "INDB.xlsx"))
    idx = {f: find(headers, f, overrides) for f in FIELDS}
    missing = [f for f in REQUIRED if idx[f] is None]
    if missing:
        sys.exit(f"Could not map required fields {missing}. Run --inspect and pass --map field=Header.")
    print("Mapped:", {f: headers[m[0]] for f, m in idx.items() if m})
    ingredients, alt_names = load_ingredients(d), load_alt_names(d)
    want = {s.strip().lower() for s in states if s.strip()}
    if want and idx["state"] is None:
        print("NOTE: no state/region column found in INDB.xlsx, importing all recipes.")

    def raw(r: list, f: str):
        return r[idx[f][0]] if idx[f] else None

    def val(r: list, f: str) -> float | None:
        v = num(raw(r, f))
        return round(v * idx[f][1], 3) if v is not None else None

    out = []
    for r in rows:
        code, name = str(raw(r, "code") or "").strip(), str(raw(r, "name") or "").strip()
        name_norm = normalise(name)
        if not name_norm or not code or code == "None":
            continue
        state = str(raw(r, "state")).strip() if raw(r, "state") else None
        if want and state and state.lower() not in want:
            continue
        text = " ".join([name, *ingredients.get(code, [])])
        kcal_100, kcal_serving = val(r, "kcal_100"), val(r, "kcal_serving")
        out.append({
            "code": code, "name": name, "name_norm": name_norm,
            "aliases": sorted({a for a in (normalise(x) for x in alt_names.get(code, set())) if a and a != name_norm}),
            "category": h(raw(r, "category")) or None, "region_states": [state] if state else [],
            "diet": "nonveg" if NONVEG.search(text) else "eggetarian" if EGG.search(text) else "veg",
            "tags": derive_tags(name),
            "serving_g": round(kcal_serving / kcal_100 * 100, 1) if kcal_100 and kcal_serving else None,
            "serving_desc": str(raw(r, "serving_desc")).strip() if raw(r, "serving_desc") else None,
            **{f: val(r, f) for f in NUTRIENTS},
            "attribution": ATTRIBUTION,
        })
    return out


def ingest(d: str, overrides: dict, states: list[str], dry_run: bool) -> None:
    rows = build_rows(d, overrides, states)
    if dry_run:
        for r in rows[:5]:
            print({k: r[k] for k in ("code", "name", "diet", "category", "serving_g", "kcal_100", "protein_100")})
        print(f"Dry run: {len(rows)} recipes would be imported.")
        return
    url = get_settings().database_url
    if not url:
        sys.exit("DATABASE_URL is not set in backend/.env")
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        for i in range(0, len(rows), 200):
            cur.executemany(UPSERT, rows[i:i + 200])
            print(f"  {min(i + 200, len(rows))}/{len(rows)}", flush=True)
    print(f"Imported {len(rows)} INDB recipes. Optional: python -m scripts.generate_aliases --limit 300")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="../INDB")
    ap.add_argument("--inspect", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--states", default="")
    ap.add_argument("--map", nargs="*", default=[])
    a = ap.parse_args()
    if a.inspect:
        inspect(a.dir)
    else:
        ingest(a.dir, dict(m.split("=", 1) for m in a.map), a.states.split(","), a.dry_run)
