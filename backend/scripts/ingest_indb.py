"""Import the Indian Nutrient Databank (INDB) into Supabase.

Source: https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-  (credit: Vijayakumar A, Dubasi HB,
Awasthi A, Jaacks LM. Development of an Indian Food Composition Database. Curr Dev Nutr. 2024).
Licence: published as "open-access"; no explicit data licence found -> confirm product use with Anuvaad.

Usage
  git clone https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-.git ../INDB
  python -m scripts.ingest_indb --dir ../INDB --inspect          # 1) print every sheet + header
  python -m scripts.ingest_indb --dir ../INDB                    # 2) import (auto-maps headers)
  python -m scripts.ingest_indb --dir ../INDB --map kcal_serving="unit_serving_energy_kcal"   # override a field
  python -m scripts.ingest_indb --dir ../INDB --states "Tamil Nadu,Karnataka"   # only if a state/region column exists
  python -m scripts.ingest_indb --demo                           # small labelled demo set (not INDB)

Column mapping follows INDB_Excel_Column_Mapping.xlsx (headers there are provisional, so we match flexibly).
"""
import argparse
import csv
import os
import re
import sys

import psycopg
from openpyxl import load_workbook

from app.core.config import get_settings

ATTRIBUTION = ("Indian Nutrient Databank (INDB), Anuvaad Solutions / Vijayakumar et al., Curr Dev Nutr 2024; "
               "built on ICMR-NIN IFCT 2017/2004, UK CoFID and USDA FDC (as published by INDB)")

FIELDS = {  # target field -> candidate normalized headers (first match wins)
    "code": ["food_code", "recipe_code", "code", "recipe_id"],
    "name": ["food_name", "recipe_name", "name", "common_recipe_name"],
    "kcal_100g": ["energy_kcal", "energy_kcal_100g", "kcal", "calories_kcal"],
    "protein_100g": ["protein_g", "protein"],
    "carbs_100g": ["carb_g", "carbohydrates_g", "carbohydrate_g", "carbs_g"],
    "fat_100g": ["fat_g", "total_fat_g", "fat"],
    "fiber_100g": ["fibre_g", "fiber_g", "dietary_fibre_g"],
    "sodium_mg_100g": ["sodium_mg", "sodium"],
    "kcal_serving": ["unit_serving_energy_kcal", "serving_energy_kcal", "energy_kcal_serving", "energy_kcal_per_serving"],
    "protein_serving": ["unit_serving_protein_g", "serving_protein_g", "protein_g_serving"],
    "carbs_serving": ["unit_serving_carb_g", "serving_carb_g", "carb_g_serving"],
    "fat_serving": ["unit_serving_fat_g", "serving_fat_g", "fat_g_serving"],
    "fiber_serving": ["unit_serving_fibre_g", "serving_fibre_g", "fibre_g_serving"],
    "serving_desc": ["servings_unit", "serving_unit", "serving_size", "serving"],
    "state": ["state", "states", "region", "origin_state", "cuisine_region"],
}
NONVEG = re.compile(r"chicken|mutton|fish|prawn|shrimp|crab|egg|meat|lamb|beef|pork|keema|liver", re.I)


def h(x) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(x or "").strip().lower()).strip("_")


def read_sheet(path: str) -> tuple[list[str], list[list]]:
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return [], []
    return [h(c) for c in rows[0]], [list(r) for r in rows[1:] if any(v is not None for v in r)]


def find(headers: list[str], field: str, overrides: dict) -> int | None:
    if field in overrides:
        t = h(overrides[field])
        return headers.index(t) if t in headers else None
    for cand in FIELDS[field]:
        if cand in headers:
            return headers.index(cand)
    return None


def num(v):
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


def ingest(d: str, overrides: dict, states: list[str]) -> None:
    headers, rows = read_sheet(os.path.join(d, "INDB.xlsx"))
    idx = {f: find(headers, f, overrides) for f in FIELDS}
    missing = [f for f in ("code", "name", "kcal_100g") if idx[f] is None]
    if missing:
        sys.exit(f"Could not map required fields {missing}. Run --inspect and pass --map field=Header.")
    print("Mapped:", {f: headers[i] for f, i in idx.items() if i is not None})

    ingredients: dict[str, list[tuple[str, float | None]]] = {}
    rp = os.path.join(d, "recipes.xlsx")
    if os.path.exists(rp):
        rh, rr = read_sheet(rp)
        ci = next((rh.index(c) for c in ("recipe_code", "food_code", "code") if c in rh), None)
        ni = next((i for i, c in enumerate(rh) if "ingredient" in c and "name" in c), None)
        ai = next((i for i, c in enumerate(rh) if c in ("amount", "quantity", "amount_g")), None)
        ui = next((i for i, c in enumerate(rh) if "unit" in c), None)
        if ci is not None and ni is not None:
            for r in rr:
                grams = num(r[ai]) if ai is not None and (ui is None or str(r[ui]).strip().lower() in ("g", "gm", "grams")) else None
                ingredients.setdefault(str(r[ci]).strip(), []).append((str(r[ni]).strip(), grams))

    alt_names: dict[str, set[str]] = {}
    np_ = os.path.join(d, "recipes_names.xlsx")
    if os.path.exists(np_):
        nh, nr = read_sheet(np_)
        ci = next((nh.index(c) for c in ("recipe_code", "food_code", "code") if c in nh), None)
        name_cols = [i for i, c in enumerate(nh) if "name" in c and i != ci]
        if ci is not None:
            for r in nr:
                for i in name_cols:
                    for part in re.split(r"[,/;]| or ", str(r[i] or "")):
                        if part.strip():
                            alt_names.setdefault(str(r[ci]).strip(), set()).add(part.strip())

    want = {s.strip().lower() for s in states if s.strip()}
    if want and idx["state"] is None:
        print("NOTE: no state/region column found in INDB.xlsx, importing all recipes (all are Indian recipes).")

    n = 0
    with psycopg.connect(get_settings().database_url) as conn, conn.cursor() as cur:
        for r in rows:
            code, name = str(r[idx["code"]]).strip(), str(r[idx["name"]] or "").strip()
            if not name or code in ("None", ""):
                continue
            state = str(r[idx["state"]]).strip() if idx["state"] is not None and r[idx["state"]] else None
            if want and state and state.lower() not in want:
                continue
            g = lambda f: num(r[idx[f]]) if idx[f] is not None else None  # noqa: E731
            ings = ingredients.get(code, [])
            veg = not any(NONVEG.search(i) for i, _ in ings) and not NONVEG.search(name)
            cur.execute(
                "insert into foods (source, source_code, name, state, veg, serving_desc, kcal_100g, protein_100g, "
                "carbs_100g, fat_100g, fiber_100g, sodium_mg_100g, kcal_serving, protein_serving, carbs_serving, "
                "fat_serving, fiber_serving, attribution) values ('indb',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "on conflict (source, source_code) do update set name=excluded.name, state=excluded.state, veg=excluded.veg, "
                "serving_desc=excluded.serving_desc, kcal_100g=excluded.kcal_100g, protein_100g=excluded.protein_100g, "
                "carbs_100g=excluded.carbs_100g, fat_100g=excluded.fat_100g, fiber_100g=excluded.fiber_100g, "
                "sodium_mg_100g=excluded.sodium_mg_100g, kcal_serving=excluded.kcal_serving, "
                "protein_serving=excluded.protein_serving, carbs_serving=excluded.carbs_serving, "
                "fat_serving=excluded.fat_serving, fiber_serving=excluded.fiber_serving returning id",
                (code, name, state, veg, str(r[idx["serving_desc"]]) if idx["serving_desc"] is not None and r[idx["serving_desc"]] else None,
                 g("kcal_100g"), g("protein_100g"), g("carbs_100g"), g("fat_100g"), g("fiber_100g"), g("sodium_mg_100g"),
                 g("kcal_serving"), g("protein_serving"), g("carbs_serving"), g("fat_serving"), g("fiber_serving"),
                 ATTRIBUTION))
            fid = cur.fetchone()[0]
            for nm in {name, *alt_names.get(code, set())}:
                _alias(cur, fid, nm, "original")
            for ing, grams in ings:
                cur.execute("insert into food_ingredients (food_id, ingredient, grams) values (%s,%s,%s) "
                            "on conflict do nothing", (fid, ing, grams))
            # if n % 100 == 0:
            print(f"Processed {n}/{len(rows)} recipes...", flush=True)
            n += 1
        conn.commit()
    print(f"Imported {n} INDB recipes. Next: python -m scripts.generate_aliases --langs ta-IN,hi-IN,kn-IN")


def _alias(cur, fid, text: str, kind: str, lang: str = "en-IN") -> None:
    from app.services.knowledge.normalize import norm
    nn = norm(text)
    if nn:
        cur.execute("insert into food_aliases (food_id, alias, alias_norm, language_code, script, kind) "
                    "select %s,%s,%s,%s,%s,%s where not exists (select 1 from food_aliases where food_id=%s and alias_norm=%s)",
                    (fid, text, nn, lang, "latin" if text.isascii() else None, kind, fid, nn))


def demo() -> None:
    path = os.path.join(os.path.dirname(__file__), "..", "data", "demo_foods.csv")
    with open(path, encoding="utf-8") as f, psycopg.connect(get_settings().database_url) as conn, conn.cursor() as cur:
        rows = list(csv.DictReader(f))
        for r in rows:
            cur.execute(
                "insert into foods (source, source_code, name, veg, serving_desc, serving_g, kcal_serving, protein_serving, "
                "carbs_serving, fat_serving, fiber_serving, cooking_method, attribution) values "
                "('demo_seed',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (source, source_code) do update set "
                "name=excluded.name returning id",
                (r["code"], r["name"], r["veg"] == "1", r["serving_desc"], num(r["serving_g"]), num(r["kcal"]),
                 num(r["protein_g"]), num(r["carbs_g"]), num(r["fat_g"]), num(r["fiber_g"]), r["cooking_method"],
                 "BiteMe demo approximations (NOT INDB). Replace by running the INDB import."))
            fid = cur.fetchone()[0]
            for a in [r["name"], *[x for x in r["aliases"].split("|") if x]]:
                _alias(cur, fid, a, "original")
        conn.commit()
    print(f"Loaded {len(rows)} demo dishes (tier shows as 'estimated').")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir")
    ap.add_argument("--inspect", action="store_true")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--states", default="")
    ap.add_argument("--map", nargs="*", default=[])
    a = ap.parse_args()
    if a.demo:
        demo()
    elif a.inspect:
        inspect(a.dir)
    else:
        ingest(a.dir, dict(m.split("=", 1) for m in a.map), a.states.split(","))
