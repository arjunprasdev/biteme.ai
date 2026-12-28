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

Food graph (v3.1 B2; skip with --no-graph): every ingredient code in recipes.xlsx becomes an `ingredients` row;
UK_fct.xlsx and US_fct.xlsx give composition (sources `indb_uk_fct`, `indb_us_fct`; 'Tr' = 0, 'N'/'NA' = unknown)
with their USDA retention-factor code; USDA_nrf.xlsx becomes the `retention_factors` rule; each recipe becomes an
active `recipes(origin='indb')` version with `recipe_ingredients` linked to `food_ingredients`, in grams converted
exactly as INDB.do does (INDB_UNIT_RULES). The ICMR-NIN IFCT composition is not public (request from NIN), so
IFCT-coded ingredients have no composition row until it is licensed. Dishes get role/family/cuisine from
app.services.nutrition.classify.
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
from app.services.nutrition.classify import classify  # noqa: E402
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
    "sfa_serving, dataset_source, source_url, nutrients_per_100g, nutrients_per_serving, attribution, role, family, "
    "cuisine, course, source_id, confidence) values "
    "('indb', %(code)s, %(name)s, %(name_norm)s, %(aliases)s, %(category)s, %(region_states)s, %(diet)s, %(tags)s, "
    "%(serving_g)s, %(serving_desc)s, %(kcal_100)s, %(protein_100)s, %(carbs_100)s, %(fat_100)s, %(fibre_100)s, "
    "%(sugar_100)s, %(sodium_100)s, %(sfa_100)s, %(kcal_serving)s, %(protein_serving)s, %(carbs_serving)s, "
    "%(fat_serving)s, %(fibre_serving)s, %(sugar_serving)s, %(sodium_serving)s, %(sfa_serving)s, %(dataset_source)s, "
    "%(source_url)s, %(nutrients_per_100g)s, %(nutrients_per_serving)s, %(attribution)s, %(role)s, %(family)s, "
    "%(cuisine)s, %(course)s, %(source_id)s, %(confidence)s) "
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
    "attribution=excluded.attribution, role=excluded.role, family=excluded.family, cuisine=excluded.cuisine, "
    "course=excluded.course, source_id=excluded.source_id, confidence=excluded.confidence, updated_at=now() returning id")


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


# INDB.do (lines 166-210) converts amounts with factors that depend on the IFCT food category (first letter of the
# food code). Stata applies each `replace` in order, so the LAST matching rule wins. Ported verbatim; units that no
# rule covers (nos, sheet, drops) stay unknown, as in INDB.
INDB_UNIT_RULES: list[tuple[str, str | None, float]] = [
    ("g", None, 1), ("tsp", "GHBU", 2), ("tbsp", "DGHBU", 7), ("tsp", "D", 2), ("tbsp", "F", 40), ("ml", "GHIVX", 1),
    ("tsp", "A", 2.5), ("tsp", "M", 5), ("tbsp", "A", 7), ("tsp", "V", 2), ("tsp", "T", 4), ("tbsp", "T", 13.5),
    ("tsp", "XW", 6), ("tbsp", "XW", 20), ("tsp", "I", 4), ("tbsp", "I", 12), ("c", "I", 200), ("tbsp", "Z", 15),
    ("tsp", "L", 5), ("tbsp", "L", 15), ("c", "L", 240), ("ml", "L", 1), ("sprig", "GUCA", 2), ("tsp", "C", 0.5),
    ("tbsp", "C", 5), ("tsp", "T", 4), ("ml", "T", 1), ("c", None, 240), ("ml", "K", 1), ("ml", "E", 1),
    ("tsp", "KE", 5), ("tsp", "E", 5), ("tbsp", "KE", 15), ("tbsp", "E", 15), ("tbsp", "V", 8), ("c", "L", 240),
    ("small", "G", 2),
]


def indb_grams(amount: float | None, unit: str | None, food_code: str | None, food_name: str | None) -> float | None:
    """Grams exactly as INDB.do derives them (the basis of INDB's published per-100 g values)."""
    if amount is None or not food_code:
        return None
    u, category = (unit or "").strip().lower(), food_code.strip()[:1].upper()
    grams = None
    for rule_unit, categories, factor in INDB_UNIT_RULES:
        if u == rule_unit and (categories is None or category in categories):
            grams = amount * factor
    if (food_name or "").strip().upper() == "FENUGREEK LEAVES":
        grams = amount * 2
    if u == "pinch":
        grams = 0.125
    return round(grams, 4) if grams is not None else None


FCT_FIELDS = {"kcal": ("energy_kcal", 1), "protein_g": ("protein_g", 1), "carbs_g": ("carb_g", 1),
              "fat_g": ("fat_g", 1), "fibre_g": ("fibre_g", 1), "sugar_g": ("freesugar_g", 1),
              "sodium_mg": ("sodium_mg", 1), "sfa_g": ("sfa_mg", 0.001)}


def fct_value(v) -> float | None:
    """UK/US FCT cells: 'Tr' (trace) = 0; 'N' / 'NA' / blank = unknown."""
    if isinstance(v, str) and v.strip().lower() in ("tr", "trace"):
        return 0.0
    return num(v)


def load_fct(path: str) -> list[dict]:
    """INDB's UK_fct.xlsx / US_fct.xlsx gap-fill sheets: per-100 g composition keyed by the INDB food code."""
    if not os.path.exists(path):
        return []
    hs, rows = read_sheet(path)
    col = {name: i for i, name in enumerate(hs)}
    out = []
    for r in rows:
        code = str(r[col["food_code"]] or "").strip()
        if not code or code == "None":
            continue
        per_100g = {}
        for key, (header, scale) in FCT_FIELDS.items():
            v = fct_value(r[col[header]]) if header in col else None
            per_100g[key] = round(v * scale, 4) if v is not None else None
        rf = r[col["retention_factor"]] if "retention_factor" in col else None
        out.append({"code": code, "code_org": str(r[col["food_code_org"]] or "").strip() or None,
                    "name": str(r[col["food_name"]] or "").strip(), "per_100g": per_100g,
                    "retention": str(int(rf)) if num(rf) is not None else None})
    return out


def load_retention_factors(path: str) -> dict:
    """USDA_nrf.xlsx -> {code: {description, <nutrient>: percent}} (the `retention_factors` rule)."""
    if not os.path.exists(path):
        return {}
    hs, rows = read_sheet(path)
    factors = {}
    for r in rows:
        code = num(r[0])
        if code is None:
            continue
        entry = {"description": str(r[1] or "").strip()}
        for i, header in enumerate(hs[2:], start=2):
            v = num(r[i])
            if v is not None and header.startswith("usda_rf_"):
                entry[header.removeprefix("usda_rf_")] = v
        factors[str(int(code))] = entry
    return {"source": "USDA Table of Nutrient Retention Factors, Release 6 (2007), as published in INDB USDA_nrf.xlsx",
            "factors": factors}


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
                food_code = str(r[fi]).strip() if fi is not None and r[fi] else None
                fct_name = str(r[ni] or "").strip()
                out.setdefault(recipe_code, []).append({
                    "ingredient": ingredient,
                    "ingredient_norm": ingredient_norm,
                    "source_food_code": food_code,
                    "amount": amount,
                    "unit": unit or None,
                    "grams": amount_to_grams(amount, unit),
                    "indb_grams": indb_grams(amount, unit, food_code, fct_name),
                    "fct_name": fct_name,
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
    """INDB's per-serving values are per ONE serving unit (INDB.do: total / no_of_servings / size_of_servings),
    so the description names one unit ("1 slice"), not the serving size ("2 slices")."""
    if spec and spec.get("unit"):
        return f"1 {spec['unit']}"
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
        indb_total_g = sum(i["indb_grams"] for i in food_ingredients if i["indb_grams"] is not None)
        # Serving units in the recipe (no_of_servings × size_of_servings): what INDB's per-serving values are per.
        servings = ((spec or {}).get("count") or 1) * ((spec or {}).get("size") or 1)
        total_g = indb_total_g or recipe_grams
        serving_g = round(total_g / servings, 1) if total_g > 0 else None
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
        cls = classify(name, source="indb")
        out.append({
            "code": code, "name": name, "name_norm": name_norm,
            "role": cls.role, "family": cls.family, "cuisine": cls.cuisine, "course": cls.course,
            "source_id": None, "confidence": 0.9,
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
            "servings": servings,
        })
    return out


def implied_total_g(row: dict) -> float | None:
    """INDB's per-100 g values are total nutrients over total raw grams; with per-serving = total / servings, the
    recipe weight INDB used is kcal_serving × servings / kcal_100 × 100."""
    if row.get("kcal_100") and row.get("kcal_serving"):
        return row["kcal_serving"] * row["servings"] / row["kcal_100"] * 100
    return None


def recipe_lines(row: dict) -> list[dict]:
    return [i for i in row["ingredients"] if i["source_food_code"] and i["indb_grams"] is not None]


def unit_port_check(rows: list[dict]) -> dict:
    """How closely INDB_UNIT_RULES reproduce INDB's own recipe weights (median absolute % difference)."""
    diffs = []
    for row in rows:
        implied = implied_total_g(row)
        total = sum(i["indb_grams"] for i in recipe_lines(row))
        if implied and total:
            diffs.append(abs(total - implied) / implied * 100)
    diffs.sort()
    return {"recipes_compared": len(diffs), "median_abs_pct_diff": round(diffs[len(diffs) // 2], 2) if diffs else None,
            "within_1pct": sum(d <= 1 for d in diffs), "within_5pct": sum(d <= 5 for d in diffs)}


def ingredient_names(rows: list[dict], fct_rows: list[dict]) -> dict[str, str]:
    names = {f["code"]: f["name"] for f in fct_rows if f["name"]}
    for row in rows:
        for item in row["ingredients"]:
            code = item["source_food_code"]
            if code and code not in names and (item["fct_name"] or item["ingredient"]):
                names[code] = item["fct_name"] or item["ingredient"]
    return names


def sync_graph_sources(cur) -> dict[str, int]:
    cur.execute("select code, id from nutrient_sources where code in ('indb','indb_us_fct','indb_uk_fct','indb_usda_nrf')")
    found = dict(cur.fetchall())
    missing = {"indb", "indb_us_fct", "indb_uk_fct"} - set(found)
    if missing:
        sys.exit(f"nutrient_sources rows {sorted(missing)} are missing: apply migration 007_food_graph.sql first")
    return found


def sync_ingredients(cur, names: dict[str, str]) -> dict[str, int]:
    ids = {}
    for code, name in names.items():
        norm = normalise(name) or re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()
        cur.execute("insert into ingredients (canonical_name, name_norm) values (%s, %s) on conflict (name_norm) "
                    "do update set canonical_name=ingredients.canonical_name returning id", (name, norm))
        ids[code] = cur.fetchone()[0]
    return ids


def sync_compositions(cur, fct_rows: list[dict], source_id: int, ids: dict[str, int]) -> int:
    rows = [(ids[f["code"]], source_id, f["code_org"] or f["code"],
             Jsonb({k: v for k, v in f["per_100g"].items() if v is not None}), f["retention"])
            for f in fct_rows if f["code"] in ids and f["per_100g"].get("kcal") is not None]
    cur.executemany(
        "insert into ingredient_nutrients (ingredient_id, source_id, source_code, per_100g, retention_profile) "
        "values (%s, %s, %s, %s, %s) on conflict (ingredient_id, source_id) do update set "
        "source_code=excluded.source_code, per_100g=excluded.per_100g, retention_profile=excluded.retention_profile",
        rows)
    return len(rows)


def sync_rule(cur, key: str, version: int, value: dict) -> None:
    cur.execute("update nutrition_rules set active=false where key=%s and version<>%s and active", (key, version))
    cur.execute("insert into nutrition_rules (key, version, value, active) values (%s, %s, %s, true) "
                "on conflict (key, version) do update set value=excluded.value, active=true", (key, version, Jsonb(value)))


def sync_recipe(cur, food_id: int, row: dict, ids: dict[str, int], fi_ids: list[int], source_ids: list[int]) -> str:
    """Make the INDB recipe the active origin='indb' version; a new version only when the lines changed.
    Returns 'created' | 'updated' | 'unchanged' | 'skipped'."""
    linked = [(fi_id, item) for fi_id, item in zip(fi_ids, row["ingredients"])
              if item["source_food_code"] in ids and item["indb_grams"] is not None]
    if not linked:
        return "skipped"
    signature = [(ids[item["source_food_code"]], round(item["indb_grams"], 2)) for _, item in linked]
    total_g = sum(item["indb_grams"] for _, item in linked)
    servings = row["servings"] or 1
    cur.execute("select id from recipes where food_id=%s and origin='indb' and status='active'", (food_id,))
    active = cur.fetchone()
    status = "created"
    if active:
        cur.execute("select id, ingredient_id, grams_raw from recipe_ingredients where recipe_id=%s order by id",
                    (active[0],))
        existing = cur.fetchall()
        if [(r[1], round(float(r[2]), 2)) for r in existing] == signature:
            cur.executemany("update recipe_ingredients set food_ingredient_id=%s where id=%s",
                            [(fi_id, r[0]) for (fi_id, _), r in zip(linked, existing)])
            cur.execute("update recipes set source_ids=%s where id=%s", (source_ids, active[0]))
            return "unchanged"
        cur.execute("update recipes set status='superseded' where id=%s", (active[0],))
        status = "updated"
    cur.execute(
        "insert into recipes (food_id, origin, servings, serving_g, cooked_weight_g, confidence, version, source_ids) "
        "select %(f)s, 'indb', %(s)s, %(sg)s, %(cw)s, 0.9, coalesce(max(version), 0) + 1, %(src)s "
        "from recipes where food_id=%(f)s and origin='indb' returning id",
        {"f": food_id, "s": servings, "sg": round(total_g / servings, 1), "cw": round(total_g, 1), "src": source_ids})
    recipe_id = cur.fetchone()[0]
    cur.executemany(
        "insert into recipe_ingredients (recipe_id, ingredient_id, raw_name, grams_raw, mapping_confidence, "
        "food_ingredient_id) values (%s, %s, %s, %s, 1.0, %s)",
        [(recipe_id, ids[item["source_food_code"]], item["ingredient_source_name"] or item["ingredient"],
          item["indb_grams"], fi_id) for fi_id, item in linked])
    return status


def ingest(d: str, overrides: dict, dry_run: bool, graph: bool = True) -> None:
    rows = build_rows(d, overrides)
    fct = {"indb_uk_fct": load_fct(os.path.join(d, "UK_fct.xlsx")),
           "indb_us_fct": load_fct(os.path.join(d, "US_fct.xlsx"))}
    retention = load_retention_factors(os.path.join(d, "USDA_nrf.xlsx"))
    if dry_run:
        for r in rows[:5]:
            print({k: r[k] for k in ("code", "name", "diet", "category", "role", "family", "cuisine", "dataset_source",
                                     "serving_desc", "serving_g", "kcal_100", "kcal_serving", "protein_100")})
        codes = {i["source_food_code"] for r in rows for i in r["ingredients"] if i["source_food_code"]}
        fct_codes = {f["code"] for sheet in fct.values() for f in sheet}
        print(f"Dry run: {len(rows)} recipes; {len(codes)} ingredient codes, {len(codes & fct_codes)} with UK/US "
              f"composition; {len(retention.get('factors', {}))} retention factors")
        print("INDB unit-rule port vs INDB recipe weights:", unit_port_check(rows))
        return
    url = get_settings().database_url
    if not url:
        sys.exit("DATABASE_URL is not set in backend/.env")
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        sources = sync_graph_sources(cur) if graph else {}
        ids: dict[str, int] = {}
        if graph:
            ids = sync_ingredients(cur, ingredient_names(rows, [f for sheet in fct.values() for f in sheet]))
            comps = {code: sync_compositions(cur, sheet, sources[code], ids) for code, sheet in fct.items()}
            if retention.get("factors"):
                sync_rule(cur, "retention_factors", 1, retention)
            print(f"  {len(ids)} ingredients; compositions {comps}; {len(retention.get('factors', {}))} retention factors")
        stats: dict[str, int] = {}
        for i, row in enumerate(rows, start=1):
            row["source_id"] = sources.get("indb")
            cur.execute(UPSERT, row)
            food_id = cur.fetchone()[0]
            cur.execute("delete from food_ingredients where food_id=%s", (food_id,))
            fi_ids: list[int] = []
            if row["ingredients"]:
                cur.executemany(
                    "insert into food_ingredients "
                    "(food_id, ingredient, ingredient_norm, source_food_code, amount, unit, grams, ingredient_id) "
                    "values (%s,%s,%s,%s,%s,%s,%s,%s) returning id",
                    [(food_id, item["ingredient"], item["ingredient_norm"], item["source_food_code"],
                      item["amount"], item["unit"], item["grams"], ids.get(item["source_food_code"] or ""))
                     for item in row["ingredients"]], returning=True)
                while True:
                    fi_ids.append(cur.fetchone()[0])
                    if not cur.nextset():
                        break
            if graph:
                source_ids = [sources["indb"]]
                if row["source_url"]:
                    cur.execute(
                        "insert into nutrient_sources (kind, url, title, publisher, attribution) "
                        "values ('web_page', %s, %s, 'INDB open-source recipe', %s) "
                        "on conflict (url) where kind = 'web_page' and url is not null do update set "
                        "title=excluded.title, retrieved_at=now() returning id",
                        (row["source_url"], f"Recipe: {row['name']}", ATTRIBUTION))
                    source_ids.append(cur.fetchone()[0])
                outcome = sync_recipe(cur, food_id, row, ids, fi_ids, source_ids)
                stats[outcome] = stats.get(outcome, 0) + 1
            if i % 100 == 0 or i == len(rows):
                print(f"  {i}/{len(rows)} recipes", flush=True)
    print(f"Imported {len(rows)} INDB recipes. Recipes: {stats or 'graph skipped'}. "
          f"Optional: python -m scripts.generate_aliases --limit 300")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="../INDB")
    ap.add_argument("--inspect", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-graph", action="store_true", help="v1 behaviour only: foods + food_ingredients")
    ap.add_argument("--map", nargs="*", default=[])
    a = ap.parse_args()
    if a.inspect:
        inspect(a.dir)
    else:
        ingest(a.dir, dict(m.split("=", 1) for m in a.map), a.dry_run, graph=not a.no_graph)
