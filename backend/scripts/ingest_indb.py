"""Import the Indian Nutrient Databank (INDB) into `foods`.

Source: https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-  (credit: Vijayakumar A, Dubasi HB,
Awasthi A, Jaacks LM. Development of an Indian Food Composition Database. Curr Dev Nutr. 2024).
Licence: published as "open-access"; no explicit data licence found -> confirm product use with Anuvaad.

Usage (from backend/)
  git clone https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-.git ../INDB
  python -m scripts.ingest_indb --dir ../INDB --inspect          # 1) print every sheet + header
  python -m scripts.ingest_indb --dir ../INDB --dry-run          # 2) show mapped source fields and sample values
  python -m scripts.ingest_indb --dir ../INDB                    # 3) import foods and recipe ingredients

The importer maps the checked-in INDB.xlsx, recipes.xlsx, recipes_names.xlsx, recipes_servingsize.xlsx,
and recipe_links.xlsx workbooks from the public GitHub repository. This dataset has no state/category field;
app categories are inferred from recipe names and state filtering is intentionally not offered.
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
from psycopg.types.json import Jsonb  # noqa: E402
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
    "protein_serving": [("unit_serving_protein_g", 1)],
    "carbs_serving": [("unit_serving_carb_g", 1)],
    "fat_serving": [("unit_serving_fat_g", 1)],
    "fibre_serving": [("unit_serving_fibre_g", 1)],
    "sugar_serving": [("unit_serving_freesugar_g", 1)],
    "sodium_serving": [("unit_serving_sodium_mg", 1)],
    "sfa_serving": [("unit_serving_sfa_mg", 0.001)],
    "serving_desc": [("servings_unit", 1), ("serving_unit", 1), ("serving_size", 1), ("serving", 1)],
    "dataset_source": [("primarysource", 1)],
}
REQUIRED = ("code", "name", "kcal_100")
NUTRIENTS_100G = (
    "energy_kj", "energy_kcal", "carb_g", "protein_g", "fat_g", "freesugar_g", "fibre_g", "sfa_mg", "mufa_mg",
    "pufa_mg", "cholesterol_mg", "calcium_mg", "phosphorus_mg", "magnesium_mg", "sodium_mg", "potassium_mg",
    "iron_mg", "copper_mg", "selenium_ug", "chromium_mg", "manganese_mg", "molybdenum_mg", "zinc_mg", "vita_ug",
    "vite_mg", "vitd2_ug", "vitd3_ug", "vitk1_ug", "vitk2_ug", "folate_ug", "vitb1_mg", "vitb2_mg", "vitb3_mg",
    "vitb5_mg", "vitb6_mg", "vitb7_ug", "vitb9_ug", "vitc_mg", "carotenoids_ug",
)
CORE_NUTRIENTS = (
    "kcal_100", "protein_100", "carbs_100", "fat_100", "fibre_100", "sugar_100", "sodium_100", "sfa_100",
    "kcal_serving", "protein_serving", "carbs_serving", "fat_serving", "fibre_serving", "sugar_serving",
    "sodium_serving", "sfa_serving",
)
NONVEG = re.compile(r"chicken|mutton|fish|prawn|shrimp|crab|meat|lamb|beef|pork|keema|liver|goat", re.I)
EGG = re.compile(r"\beggs?\b", re.I)  # not "eggplant"
JAIN_EXCLUDED = re.compile(r"\b(onion|garlic|potato|aloo|carrot|beetroot|radish|ginger|kanda)\b", re.I)

UPSERT = (
    "insert into foods (source, source_code, name, name_norm, aliases, category, region_states, diet, tags, "
    "serving_g, serving_desc, kcal_100, protein_100, carbs_100, fat_100, fibre_100, sugar_100, sodium_100, sfa_100, "
    "kcal_serving, protein_serving, carbs_serving, fat_serving, fibre_serving, sugar_serving, sodium_serving, "
    "sfa_serving, dataset_source, source_url, nutrients_per_100g, nutrients_per_serving, attribution) values "
    "('indb', %(code)s, %(name)s, %(name_norm)s, %(aliases)s, %(category)s, %(region_states)s, %(diet)s, %(tags)s, "
    "%(serving_g)s, %(serving_desc)s, %(kcal_100)s, %(protein_100)s, %(carbs_100)s, %(fat_100)s, %(fibre_100)s, "
    "%(sugar_100)s, %(sodium_100)s, %(sfa_100)s, %(kcal_serving)s, %(protein_serving)s, %(carbs_serving)s, "
    "%(fat_serving)s, %(fibre_serving)s, %(sugar_serving)s, %(sodium_serving)s, %(sfa_serving)s, %(dataset_source)s, "
    "%(source_url)s, %(nutrients_per_100g)s, %(nutrients_per_serving)s, %(attribution)s) "
    "on conflict (source, source_code) do update set name=excluded.name, name_norm=excluded.name_norm, "
    # keep aliases added later by generate_aliases
    "aliases=array(select distinct unnest(foods.aliases || excluded.aliases)), category=excluded.category, "
    "region_states=excluded.region_states, diet=excluded.diet, tags=excluded.tags, serving_g=excluded.serving_g, "
    "serving_desc=excluded.serving_desc, kcal_100=excluded.kcal_100, protein_100=excluded.protein_100, "
    "carbs_100=excluded.carbs_100, fat_100=excluded.fat_100, fibre_100=excluded.fibre_100, "
    "sugar_100=excluded.sugar_100, sodium_100=excluded.sodium_100, sfa_100=excluded.sfa_100, "
    "kcal_serving=excluded.kcal_serving, protein_serving=excluded.protein_serving, "
    "carbs_serving=excluded.carbs_serving, fat_serving=excluded.fat_serving, fibre_serving=excluded.fibre_serving, "
    "sugar_serving=excluded.sugar_serving, sodium_serving=excluded.sodium_serving, sfa_serving=excluded.sfa_serving, "
    "dataset_source=excluded.dataset_source, source_url=excluded.source_url, "
    "nutrients_per_100g=excluded.nutrients_per_100g, nutrients_per_serving=excluded.nutrients_per_serving, "
    "attribution=excluded.attribution returning id")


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


def amount_to_grams(amount: float | None, unit: str | None) -> float | None:
    """Convert the standardized recipe units used by recipes.xlsx to an approximate mass."""
    if amount is None:
        return None
    u = (unit or "").strip().lower()
    factor = {"g": 1, "gram": 1, "grams": 1, "ml": 1, "tsp": 5, "tbsp": 15, "c": 240, "cup": 240}.get(u)
    return round(amount * factor, 4) if factor is not None else None


def load_ingredients(d: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    p = os.path.join(d, "recipes.xlsx")
    if os.path.exists(p):
        hs, rows = read_sheet(p)
        ci = _code_col(hs)
        ni = hs.index("food_name") if "food_name" in hs else next(
            (i for i, c in enumerate(hs) if "ingredient" in c and "name" in c), None)
        oi = hs.index("ingredient_name_org") if "ingredient_name_org" in hs else None
        ai = hs.index("amount") if "amount" in hs else None
        ui = hs.index("unit") if "unit" in hs else None
        fi = hs.index("food_code") if "food_code" in hs else None
        if ci is not None and ni is not None:
            for r in rows:
                recipe_code = str(r[ci] or "").strip()
                ingredient = str(r[ni] or (r[oi] if oi is not None else "") or "").strip()
                ingredient_norm = normalise(ingredient)
                if not recipe_code or not ingredient_norm:
                    continue
                amount = num(r[ai]) if ai is not None else None
                unit = str(r[ui] or "").strip() if ui is not None else ""
                out.setdefault(recipe_code, []).append({
                    "ingredient": ingredient,
                    "ingredient_norm": ingredient_norm,
                    "source_food_code": str(r[fi]).strip() if fi is not None and r[fi] else None,
                    "amount": amount,
                    "unit": unit or None,
                    "grams": amount_to_grams(amount, unit),
                    "ingredient_source_name": str(r[oi] or "").strip() if oi is not None else "",
                })
    return out


def load_serving_specs(d: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    p = os.path.join(d, "recipes_servingsize.xlsx")
    if not os.path.exists(p):
        return out
    hs, rows = read_sheet(p)
    ci = _code_col(hs)
    if ci is None:
        return out
    size_i = hs.index("size_of_servings") if "size_of_servings" in hs else None
    unit_i = hs.index("servings_unit") if "servings_unit" in hs else None
    count_i = hs.index("no_of_servings") if "no_of_servings" in hs else None
    for r in rows:
        code = str(r[ci] or "").strip()
        if not code:
            continue
        out[code] = {
            "size": num(r[size_i]) if size_i is not None else None,
            "unit": str(r[unit_i]).strip() if unit_i is not None and r[unit_i] else None,
            "count": num(r[count_i]) if count_i is not None else None,
        }
    return out


def load_source_urls(d: str) -> dict[str, str]:
    out: dict[str, str] = {}
    p = os.path.join(d, "recipe_links.xlsx")
    if not os.path.exists(p):
        return out
    hs, rows = read_sheet(p)
    ci = next((hs.index(c) for c in ("food_code", "recipe_code", "code") if c in hs), None)
    ui = next((hs.index(c) for c in ("link", "url", "source_url") if c in hs), None)
    if ci is not None and ui is not None:
        out = {str(r[ci]).strip(): str(r[ui]).strip() for r in rows if r[ci] and r[ui]}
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


def serving_description(spec: dict | None, workbook_unit: str | None) -> str | None:
    if spec and spec.get("unit"):
        size = spec.get("size")
        unit = spec["unit"]
        return f"{size:g} {unit}" if size is not None else unit
    return workbook_unit.strip() if workbook_unit and workbook_unit.strip() else None


def alias_norms(name: str) -> set[str]:
    """Keep local/common names in parentheses even though query normalization removes parentheticals."""
    values = {normalise(name)}
    for match in re.finditer(r"\(([^()]*)\)|\[([^\[\]]*)\]", name):
        local_name = match.group(1) or match.group(2)
        if local_name:
            values.add(normalise(local_name))
    return {value for value in values if value}


def category_for(name: str) -> str:
    """The INDB repo has no category column; assign a coarse app category from the recipe name."""
    n = normalise(name)
    if re.search(r"\b(tea|coffee|juice|drink|shake|lassi|sherbet|beverage)\b", n):
        return "beverage"
    if re.search(r"\b(halwa|ladoo|laddu|jamun|kheer|barfi|burfi|cake|pudding|dessert|sweet)\b", n):
        return "sweet"
    if re.search(r"\b(biryani|pulao|pulav|rice|khichdi|khichri)\b", n):
        return "rice"
    if re.search(r"\b(dal|dhal|lentil|rajma|chole|chana|sambar)\b", n):
        return "dal"
    if re.search(r"\b(roti|chapati|naan|paratha|parantha|bread|puri|poori)\b", n):
        return "bread"
    if re.search(r"\b(soup|salad|snack|pakora|pakoda|samosa|vada|cutlet)\b", n):
        return "snack"
    if re.search(r"\b(curry|masala|korma|gravy|sabzi|bhaji)\b", n):
        return "curry"
    return "dish"


def build_rows(d: str, overrides: dict) -> list[dict]:
    headers, rows = read_sheet(os.path.join(d, "INDB.xlsx"))
    idx = {f: find(headers, f, overrides) for f in FIELDS}
    missing = [f for f in REQUIRED if idx[f] is None]
    if missing:
        sys.exit(f"Could not map required fields {missing}. Run --inspect and pass --map field=Header.")
    print("Mapped:", {f: headers[m[0]] for f, m in idx.items() if m})
    ingredients = load_ingredients(d)
    serving_specs = load_serving_specs(d)
    alt_names = load_alt_names(d)
    source_urls = load_source_urls(d)
    nutrient_idx_100g = {name: headers.index(name) for name in NUTRIENTS_100G if name in headers}
    nutrient_idx_serving = {
        name: headers.index(f"unit_serving_{name}") for name in NUTRIENTS_100G
        if f"unit_serving_{name}" in headers
    }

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
        food_ingredients = ingredients.get(code, [])
        ingredient_names = [f"{i['ingredient']} {i['ingredient_source_name']}" for i in food_ingredients]
        ingredient_text = " ".join([name, *ingredient_names])
        spec = serving_specs.get(code)
        recipe_grams = sum(i["grams"] for i in food_ingredients if i["grams"] is not None)
        servings = (spec or {}).get("count") or 1
        serving_g = round(recipe_grams / servings, 1) if recipe_grams > 0 else None
        kcal_100, kcal_serving = val(r, "kcal_100"), val(r, "kcal_serving")
        # Some workbook rows have no usable ingredient weights. Use the energy ratio only as
        # a bounded fallback; the per-serving nutrient values below remain the primary values.
        if serving_g is None and kcal_100 and kcal_serving:
            estimated_g = kcal_serving / kcal_100 * 100
            if 10 <= estimated_g <= 1500:
                serving_g = round(estimated_g, 1)
        nutrient_100g = {name: num(r[i]) for name, i in nutrient_idx_100g.items()}
        nutrient_serving = {name: num(r[i]) for name, i in nutrient_idx_serving.items()}
        dataset_source = raw(r, "dataset_source")
        has_ingredients = bool(food_ingredients)
        if NONVEG.search(ingredient_text):
            diet = "nonveg"
        elif EGG.search(ingredient_text):
            diet = "eggetarian"
        elif has_ingredients and not JAIN_EXCLUDED.search(ingredient_text):
            diet = "jain"
        else:
            diet = "veg"
        out.append({
            "code": code, "name": name, "name_norm": name_norm,
            "aliases": sorted({alias for source_name in {name, *alt_names.get(code, set())}
                               for alias in alias_norms(source_name) if alias != name_norm}),
            "category": category_for(name), "region_states": [],
            "diet": diet,
            "tags": derive_tags(name),
            "serving_g": serving_g,
            "serving_desc": serving_description(spec, raw(r, "serving_desc")) or "1 serving",
            **{f: val(r, f) for f in CORE_NUTRIENTS},
            "dataset_source": str(dataset_source).strip() if dataset_source else None,
            "source_url": source_urls.get(code),
            "nutrients_per_100g": Jsonb(nutrient_100g),
            "nutrients_per_serving": Jsonb(nutrient_serving),
            "attribution": ATTRIBUTION,
            "ingredients": food_ingredients,
        })
    return out


def ingest(d: str, overrides: dict, dry_run: bool) -> None:
    rows = build_rows(d, overrides)
    if dry_run:
        for r in rows[:5]:
            print({k: r[k] for k in ("code", "name", "diet", "category", "dataset_source", "serving_desc",
                                     "serving_g", "kcal_100", "kcal_serving", "protein_100", "protein_serving")})
        print(f"Dry run: {len(rows)} recipes would be imported.")
        return
    url = get_settings().database_url
    if not url:
        sys.exit("DATABASE_URL is not set in backend/.env")
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        for i, row in enumerate(rows, start=1):
            cur.execute(UPSERT, row)
            food_id = cur.fetchone()[0]
            cur.execute("delete from food_ingredients where food_id=%s", (food_id,))
            if row["ingredients"]:
                cur.executemany(
                    "insert into food_ingredients "
                    "(food_id, ingredient, ingredient_norm, source_food_code, amount, unit, grams) "
                    "values (%s,%s,%s,%s,%s,%s,%s)",
                    [(food_id, item["ingredient"], item["ingredient_norm"], item["source_food_code"],
                      item["amount"], item["unit"], item["grams"]) for item in row["ingredients"]])
            if i % 100 == 0 or i == len(rows):
                print(f"  {i}/{len(rows)} recipes", flush=True)
    print(f"Imported {len(rows)} INDB recipes. Optional: python -m scripts.generate_aliases --limit 300")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="../INDB")
    ap.add_argument("--inspect", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--map", nargs="*", default=[])
    a = ap.parse_args()
    if a.inspect:
        inspect(a.dir)
    else:
        ingest(a.dir, dict(m.split("=", 1) for m in a.map), a.dry_run)
