"""Import USDA FoodData Central (FDC) bulk CSV downloads into the food graph (ARCHITECTURE-v3.1 §3).

  Foundation + SR Legacy -> ingredients + ingredient_nutrients     (sources usda_foundation, usda_sr_legacy)
  FNDDS (survey foods)   -> foods(source='usda') + recipes(origin='fndds') linked to SR Legacy ingredients
  Branded (optional)     -> products (large: ~450 MB zip; use --branded-limit)
  --gap-fill CSV         -> composition for INDB's IFCT-coded ingredients from the curated SR Legacy mapping
                            (data/indb_usda_gapfill.csv; IFCT composition itself is not public)

Usage (from backend/):
  python -m scripts.ingest_usda --download --cache data/usda                 # fetch the pinned releases (not Branded)
  python -m scripts.ingest_usda --cache data/usda --foundation --sr-legacy --fndds --gap-fill [--dry-run]
  python -m scripts.ingest_usda --cache data/usda --branded --branded-limit 50000      # optional, after --download-branded

Releases are pinned in RELEASES (Foundation 2026-10-29 is published without food.csv / food_nutrient.csv, so
2026-04-30 is used). Values are per 100 g; nutrients map by FDC nutrient id (NUTRIENT_IDS). Licence: USDA states
FDC is public domain (CC0) — kept `pending` in nutrient_sources until verified per data type; attribution is shown.
Re-runs are idempotent: rows upsert by FDC id and a recipe gets a new version only when its lines change.
"""
from __future__ import annotations

import argparse
import csv
import io
import re
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402
from psycopg.types.json import Jsonb  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.services.nutrition.classify import classify  # noqa: E402
from app.services.nutrition.text import derive_diet, derive_tags, normalise  # noqa: E402
from scripts.ingest_indb import category_for  # noqa: E402

FDC_BASE = "https://fdc.nal.usda.gov/fdc-datasets/"
RELEASES = {
    "foundation": "FoodData_Central_foundation_food_csv_2026-04-30",
    "sr_legacy": "FoodData_Central_sr_legacy_food_csv_2018-04",
    "fndds": "FoodData_Central_survey_food_csv_2024-10-31",
    "branded": "FoodData_Central_branded_food_csv_2026-10-29",
}
DATASET_CODE = {"foundation": "usda_foundation", "sr_legacy": "usda_sr_legacy", "fndds": "usda_fndds",
                "branded": "usda_branded"}
DATA_TYPE = {"foundation": "foundation_food", "sr_legacy": "sr_legacy_food", "fndds": "survey_fndds_food",
             "branded": "branded_food"}
# First available id wins: Energy 1008, else Atwater specific (2048) / general (2047); sugars 2000 else NLEA 1063.
NUTRIENT_IDS = {"kcal": ("1008", "2048", "2047"), "protein_g": ("1003",), "carbs_g": ("1005", "1050"),
                "fat_g": ("1004", "1085"), "fibre_g": ("1079",), "sugar_g": ("2000", "1063"), "sodium_mg": ("1093",),
                "sfa_g": ("1258",)}
WANTED_NUTRIENTS = {nid for ids in NUTRIENT_IDS.values() for nid in ids}
ATTRIBUTION = {"fndds": "USDA FoodData Central — FNDDS (survey foods), release 2024-10-31",
               "foundation": "USDA FoodData Central — Foundation Foods, release 2026-04-30",
               "sr_legacy": "USDA FoodData Central — SR Legacy (2018)",
               "branded": "USDA FoodData Central — Branded Foods (no brand endorsement implied)"}
FDC_URL = "https://fdc.nal.usda.gov/food-details/{fdc}/nutrients"
GAPFILL_CSV = ROOT / "data" / "indb_usda_gapfill.csv"
SKIP_PORTION = re.compile(r"quantity not specified|not specified", re.I)


# ---------- reading FDC CSVs ----------
def find_csv(root: Path, name: str) -> Path | None:
    hits = sorted(root.rglob(name))
    return hits[0] if hits else None


def read_csv(root: Path, name: str) -> Iterator[dict]:
    path = find_csv(root, name)
    if path is None:
        return iter(())
    with path.open(newline="", encoding="utf-8") as f:
        yield from csv.DictReader(f)


def num(v) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def nutrient_number_map(root: Path) -> dict[str, str]:
    """FNDDS food_nutrient.csv keys nutrients by the legacy nutrient *number* (208 = energy) rather than the FDC
    nutrient id (1008); map number -> id via nutrient.csv. Ids are 4-digit and numbers 3-digit, so they never clash."""
    out = {}
    for r in read_csv(root, "nutrient.csv"):
        nbr = (r.get("nutrient_nbr") or "").strip()
        if nbr:
            out[nbr.removesuffix(".0")] = r["id"]
    return out


def per_100g_by_fdc(root: Path, fdc_ids: set[str]) -> dict[str, dict]:
    """Our 8 core nutrients per 100 g for each FDC id (energy and sugar fall back per NUTRIENT_IDS)."""
    by_number = nutrient_number_map(root)
    raw: dict[str, dict[str, float]] = {}
    for row in read_csv(root, "food_nutrient.csv"):
        nid = row["nutrient_id"]
        nid = nid if nid in WANTED_NUTRIENTS else by_number.get(nid, nid)
        if row["fdc_id"] in fdc_ids and nid in WANTED_NUTRIENTS:
            amount = num(row["amount"])
            if amount is not None:
                raw.setdefault(row["fdc_id"], {})[nid] = amount
    out = {}
    for fdc, values in raw.items():
        per = {}
        for key, ids in NUTRIENT_IDS.items():
            v = next((values[i] for i in ids if i in values), None)
            if v is not None:
                per[key] = round(v, 4)
        out[fdc] = per
    return out


def prefix_aliases(description: str) -> list[str]:
    """Searchable short names from FDC's comma-structured descriptions: "Rice, white, cooked, no added fat" ->
    "rice", "rice white", "rice white cooked"; "Chicken curry, NFS" -> "chicken curry"."""
    parts = [p.strip() for p in description.split(",") if p.strip()]
    parts = [p for p in parts if not re.fullmatch(r"(?i)nfs|ns as to .*", p)]
    out = []
    for i in range(1, min(len(parts), 3) + 1):
        alias = normalise(" ".join(parts[:i]))
        if alias and alias not in out:
            out.append(alias)
    full = normalise(description)
    return [a for a in out if a != full]


def categories(root: Path) -> dict[str, str]:
    out = {r["id"]: r["description"] for r in read_csv(root, "food_category.csv")}
    out.update({r["wweia_food_category"]: r["wweia_food_category_description"]
                for r in read_csv(root, "wweia_food_category.csv")})
    return out


def load_foods(root: Path, kind: str) -> list[dict]:
    cats = categories(root)
    foods = [{"fdc": r["fdc_id"], "description": r["description"].strip(), "category": cats.get(r["food_category_id"])}
             for r in read_csv(root, "food.csv") if r["data_type"] == DATA_TYPE[kind]]
    per = per_100g_by_fdc(root, {f["fdc"] for f in foods})
    for f in foods:
        f["per_100g"] = per.get(f["fdc"], {})
    return [f for f in foods if f["per_100g"].get("kcal") is not None]


def ndb_to_fdc(sr_root: Path, foundation_root: Path | None = None) -> dict[str, str]:
    """NDB number -> FDC id for FNDDS input lines. SR Legacy wins; Foundation (which reuses some SR numbers) only
    fills numbers SR Legacy does not have (newer FNDDS inputs such as "Spinach, baby")."""
    out = {r["NDB_number"]: r["fdc_id"] for r in read_csv(foundation_root, "foundation_food.csv")} \
        if foundation_root and foundation_root.exists() else {}
    out.update({r["NDB_number"]: r["fdc_id"] for r in read_csv(sr_root, "sr_legacy_food.csv")})
    return out


def load_fndds(root: Path) -> list[dict]:
    foods = {f["fdc"]: f for f in load_foods(root, "fndds")}
    codes = {r["fdc_id"]: r["food_code"] for r in read_csv(root, "survey_fndds_food.csv")}
    portions: dict[str, list[dict]] = {}
    for r in read_csv(root, "food_portion.csv"):
        grams = num(r["gram_weight"])
        if r["fdc_id"] in foods and grams and not SKIP_PORTION.search(r["portion_description"] or ""):
            portions.setdefault(r["fdc_id"], []).append({"seq": int(num(r["seq_num"]) or 0),
                                                         "desc": r["portion_description"], "g": grams})
    inputs: dict[str, list[dict]] = {}
    for r in read_csv(root, "input_food.csv"):
        if r["fdc_id"] in foods:
            inputs.setdefault(r["fdc_id"], []).append({
                "seq": int(num(r["seq_num"]) or 0), "sr_code": (r.get("sr_code") or "").strip(),
                "fdc_input": (r.get("fdc_of_input_food") or "").strip(), "description": r.get("sr_description") or "",
                "grams": num(r.get("gram_weight"))})
    for fdc, f in foods.items():
        f["food_code"] = codes.get(fdc)
        best = min(portions.get(fdc, []), key=lambda p: p["seq"], default=None)
        f["portion_desc"], f["portion_g"] = (best["desc"], best["g"]) if best else (None, None)
        f["inputs"] = sorted(inputs.get(fdc, []), key=lambda i: i["seq"])
    return list(foods.values())


def load_branded(root: Path, limit: int | None) -> list[dict]:
    foods = load_foods(root, "branded")
    if limit:
        foods = foods[:limit]
    meta = {r["fdc_id"]: r for r in read_csv(root, "branded_food.csv")}
    for f in foods:
        m = meta.get(f["fdc"], {})
        f["brand"] = (m.get("brand_name") or m.get("brand_owner") or "").strip() or None
        f["barcode"] = (m.get("gtin_upc") or "").strip() or None
        size, unit = num(m.get("serving_size")), (m.get("serving_size_unit") or "").lower()
        f["serving_g"] = size if size and unit in ("g", "grm", "ml", "mlt") else None
        f["serving_desc"] = (m.get("household_serving_fulltext") or "").strip() or None
        f["region_key"] = "US" if (m.get("market_country") or "United States") == "United States" else None
    return foods


# ---------- writing ----------
INGREDIENT_UPSERT = (
    "insert into ingredients (canonical_name, name_norm, aliases, food_group) values (%s, %s, %s, %s) "
    "on conflict (name_norm) do update set aliases=array(select distinct unnest(ingredients.aliases || excluded.aliases)), "
    "food_group=coalesce(ingredients.food_group, excluded.food_group) returning id")
NUTRIENT_UPSERT = (
    "insert into ingredient_nutrients (ingredient_id, source_id, source_code, per_100g) values (%s, %s, %s, %s) "
    "on conflict (ingredient_id, source_id) do update set source_code=excluded.source_code, per_100g=excluded.per_100g")
FOOD_UPSERT = (
    "insert into foods (source, source_code, name, name_norm, aliases, category, region_states, diet, tags, serving_g, "
    "serving_desc, kcal_100, protein_100, carbs_100, fat_100, fibre_100, sugar_100, sodium_100, sfa_100, kcal_serving, "
    "protein_serving, carbs_serving, fat_serving, fibre_serving, sugar_serving, sodium_serving, sfa_serving, "
    "dataset_source, source_url, nutrients_per_100g, nutrients_per_serving, attribution, role, family, cuisine, course, "
    "source_id, confidence) values ('usda', %(code)s, %(name)s, %(name_norm)s, %(aliases)s, %(category)s, '{}', "
    "%(diet)s, %(tags)s, %(serving_g)s, %(serving_desc)s, %(kcal_100)s, %(protein_100)s, %(carbs_100)s, %(fat_100)s, "
    "%(fibre_100)s, %(sugar_100)s, %(sodium_100)s, %(sfa_100)s, %(kcal_serving)s, %(protein_serving)s, "
    "%(carbs_serving)s, %(fat_serving)s, %(fibre_serving)s, %(sugar_serving)s, %(sodium_serving)s, %(sfa_serving)s, "
    "'usda_fndds', %(source_url)s, %(per_100g)s, %(per_serving)s, %(attribution)s, %(role)s, %(family)s, %(cuisine)s, "
    "%(course)s, %(source_id)s, 0.85) on conflict (source, source_code) do update set name=excluded.name, "
    "name_norm=excluded.name_norm, aliases=array(select distinct unnest(foods.aliases || excluded.aliases)), "
    "category=excluded.category, diet=excluded.diet, tags=excluded.tags, serving_g=excluded.serving_g, "
    "serving_desc=excluded.serving_desc, kcal_100=excluded.kcal_100, protein_100=excluded.protein_100, "
    "carbs_100=excluded.carbs_100, fat_100=excluded.fat_100, fibre_100=excluded.fibre_100, sugar_100=excluded.sugar_100, "
    "sodium_100=excluded.sodium_100, sfa_100=excluded.sfa_100, kcal_serving=excluded.kcal_serving, "
    "protein_serving=excluded.protein_serving, carbs_serving=excluded.carbs_serving, fat_serving=excluded.fat_serving, "
    "fibre_serving=excluded.fibre_serving, sugar_serving=excluded.sugar_serving, sodium_serving=excluded.sodium_serving, "
    "sfa_serving=excluded.sfa_serving, source_url=excluded.source_url, nutrients_per_100g=excluded.nutrients_per_100g, "
    "nutrients_per_serving=excluded.nutrients_per_serving, attribution=excluded.attribution, role=excluded.role, "
    "family=excluded.family, cuisine=excluded.cuisine, course=excluded.course, source_id=excluded.source_id, "
    "updated_at=now() returning id")
COLUMN = {"kcal": "kcal", "protein_g": "protein", "carbs_g": "carbs", "fat_g": "fat", "fibre_g": "fibre",
          "sugar_g": "sugar", "sodium_mg": "sodium", "sfa_g": "sfa"}


def source_ids(cur) -> dict[str, int]:
    cur.execute("select code, id from nutrient_sources where code like 'usda_%'")
    found = dict(cur.fetchall())
    if set(DATASET_CODE.values()) - set(found):
        sys.exit("USDA nutrient_sources rows are missing: apply migration 007_food_graph.sql first")
    return found


def sync_ingredients(cur, items: list[dict], source_id: int) -> dict[str, int]:
    """Foundation / SR Legacy foods -> ingredients + their composition. One ingredient per FDC id: when two
    descriptions normalise alike (normalise drops noise words) the later one keeps its FDC id in the key, so no
    composition is overwritten and every FNDDS input line can still be linked."""
    ids: dict[str, int] = {}
    taken: dict[str, str] = {}
    for item in items:
        name_norm = normalise(item["description"]) or item["description"].lower()
        if taken.setdefault(name_norm, item["fdc"]) != item["fdc"]:
            name_norm = f"{name_norm} fdc {item['fdc']}"
        cur.execute(INGREDIENT_UPSERT, (item["description"], name_norm, prefix_aliases(item["description"]),
                                        item.get("category")))
        ids[item["fdc"]] = cur.fetchone()[0]
    cur.executemany(NUTRIENT_UPSERT, [(ids[i["fdc"]], source_id, i["fdc"], Jsonb(i["per_100g"])) for i in items])
    return ids


def food_row(item: dict, source_id: int) -> dict:
    per, grams = item["per_100g"], item.get("portion_g")
    text = " ".join([item["description"], *(i["description"] for i in item.get("inputs", []))])
    cls = classify(item["description"], source="usda", category=item.get("category"))
    row = {"code": item["fdc"], "name": item["description"], "name_norm": normalise(item["description"]),
           "aliases": prefix_aliases(item["description"]), "category": category_for(item["description"]),
           "diet": derive_diet(text), "tags": derive_tags(item["description"]), "serving_g": grams,
           "serving_desc": item.get("portion_desc") or "100 g", "source_url": FDC_URL.format(fdc=item["fdc"]),
           "per_100g": Jsonb(per), "per_serving": Jsonb({k: round(v * grams / 100, 3) for k, v in per.items()}
                                                         if grams else {}),
           "attribution": ATTRIBUTION["fndds"], "role": cls.role, "family": cls.family, "cuisine": cls.cuisine,
           "course": cls.course, "source_id": source_id}
    for key, col in COLUMN.items():
        v = per.get(key)
        row[f"{col}_100"] = round(v, 2) if v is not None else None
        row[f"{col}_serving"] = round(v * grams / 100, 2) if v is not None and grams else None
    return row


def sync_recipe(cur, food_id: int, origin: str, lines: list[tuple[int, str, float]], *, servings: float = 1,
                serving_g: float | None = None, cooked_weight_g: float | None = None, confidence: float = 0.85,
                source_ids: list[int]) -> str:
    """Active recipe for (food, origin); a new version only when the (ingredient, grams) lines changed."""
    if not lines:
        return "skipped"
    signature = [(ing, round(g, 2)) for ing, _, g in lines]
    cur.execute("select id from recipes where food_id=%s and origin=%s and status='active'", (food_id, origin))
    active = cur.fetchone()
    status = "created"
    if active:
        cur.execute("select ingredient_id, grams_raw from recipe_ingredients where recipe_id=%s order by id", (active[0],))
        if [(r[0], round(float(r[1]), 2)) for r in cur.fetchall()] == signature:
            return "unchanged"
        cur.execute("update recipes set status='superseded' where id=%s", (active[0],))
        status = "updated"
    cur.execute(
        "insert into recipes (food_id, origin, servings, serving_g, cooked_weight_g, confidence, version, source_ids) "
        "select %(f)s, %(o)s, %(s)s, %(sg)s, %(cw)s, %(c)s, coalesce(max(version), 0) + 1, %(src)s from recipes "
        "where food_id=%(f)s and origin=%(o)s returning id",
        {"f": food_id, "o": origin, "s": servings, "sg": serving_g, "cw": cooked_weight_g, "c": confidence,
         "src": source_ids})
    recipe_id = cur.fetchone()[0]
    cur.executemany("insert into recipe_ingredients (recipe_id, ingredient_id, raw_name, grams_raw, mapping_confidence) "
                    "values (%s, %s, %s, %s, 1.0)", [(recipe_id, ing, name, g) for ing, name, g in lines])
    return status


def fdc_ingredient_map(cur, source_codes: list[str]) -> dict[str, int]:
    """FDC id -> ingredient id for every Foundation / SR Legacy composition already in the database."""
    cur.execute("select n.source_code, n.ingredient_id from ingredient_nutrients n join nutrient_sources s "
                "on s.id = n.source_id where s.code = any(%s) and n.source_code is not null", (source_codes,))
    return dict(cur.fetchall())


FORTIFICANT = re.compile(r"\bas ingredient\b", re.I)


def is_fortificant(inp: dict) -> bool:
    """FNDDS adds vitamins/minerals as 999xxx inputs ("Vitamin D as ingredient", milligram amounts): no macros."""
    return inp["sr_code"].startswith("999") or bool(FORTIFICANT.search(inp["description"]))


def sync_fndds(cur, items: list[dict], sources: dict[str, int], ndb_map: dict[str, str]) -> dict[str, int]:
    """FNDDS dishes -> foods + recipes. Input lines resolve to an SR Legacy ingredient (sr_code = NDB number) or,
    when the input is itself an FNDDS food (8-digit food code, e.g. "Almond milk" inside a smoothie), to an
    ingredient carrying that food's FNDDS composition (source usda_fndds). Fortificant lines are dropped."""
    fdc_ing = fdc_ingredient_map(cur, ["usda_sr_legacy", "usda_foundation"])
    by_code = {f["food_code"]: f for f in items if f.get("food_code")}
    sub_ing: dict[str, int] = {}

    def subfood_ingredient(sub: dict) -> int:
        if sub["fdc"] not in sub_ing:
            name_norm = normalise(sub["description"]) or sub["description"].lower()
            cur.execute(INGREDIENT_UPSERT, (sub["description"], name_norm, prefix_aliases(sub["description"]),
                                            sub.get("category")))
            sub_ing[sub["fdc"]] = cur.fetchone()[0]
            cur.execute(NUTRIENT_UPSERT, (sub_ing[sub["fdc"]], sources["usda_fndds"], sub["fdc"],
                                          Jsonb(sub["per_100g"])))
        return sub_ing[sub["fdc"]]

    stats: dict[str, int] = {"foods": 0, "lines": 0, "lines_mapped": 0, "fortificant_lines": 0, "subfood_lines": 0}
    for item in items:
        cur.execute(FOOD_UPSERT, food_row(item, sources["usda_fndds"]))
        food_id = cur.fetchone()[0]
        stats["foods"] += 1
        lines, unmapped = [], 0
        for inp in item["inputs"]:
            if is_fortificant(inp):
                stats["fortificant_lines"] += 1
                continue
            stats["lines"] += 1
            fdc = ndb_map.get(inp["sr_code"]) or inp["fdc_input"]
            ing = fdc_ing.get(fdc) if fdc else None
            sub = by_code.get(inp["sr_code"])
            if ing is None and sub is not None and sub["fdc"] != item["fdc"]:
                ing = subfood_ingredient(sub)
                stats["subfood_lines"] += 1
            if ing is not None and inp["grams"]:
                lines.append((ing, inp["description"], inp["grams"]))
                stats["lines_mapped"] += 1
            else:
                unmapped += 1
        # Only fully mapped recipes are stored: a partial ingredient list would understate the dish.
        if lines and not unmapped:
            outcome = sync_recipe(cur, food_id, "fndds", lines,
                                  source_ids=[sources["usda_fndds"], sources["usda_sr_legacy"],
                                              sources["usda_foundation"]])
        else:
            outcome = "partial_skipped" if item["inputs"] else "no_inputs"
        stats[outcome] = stats.get(outcome, 0) + 1
    return stats


def sync_branded(cur, items: list[dict], source_id: int) -> int:
    seen: set[str] = set()
    rows = []
    for f in items:
        barcode = f["barcode"] if f["barcode"] and f["barcode"] not in seen else None
        if barcode:
            seen.add(barcode)
        per = f["per_100g"]
        per_serving = {k: round(v * f["serving_g"] / 100, 3) for k, v in per.items()} if f["serving_g"] else {}
        rows.append((f["brand"], f["description"], normalise(f["description"]), barcode, f["serving_desc"],
                     f["serving_g"], Jsonb(per_serving), Jsonb(per), source_id, f["fdc"], f["region_key"]))
    cur.executemany(
        "insert into products (brand, name, name_norm, barcode, serving_desc, serving_g, per_serving, per_100g, "
        "source_id, source_code, region_key) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
        "on conflict (source_id, source_code) where source_code is not null do update set brand=excluded.brand, "
        "name=excluded.name, name_norm=excluded.name_norm, serving_desc=excluded.serving_desc, "
        "serving_g=excluded.serving_g, per_serving=excluded.per_serving, per_100g=excluded.per_100g, "
        "region_key=excluded.region_key", rows)
    return len(rows)


def gap_fill(cur, csv_path: Path, sources: dict[str, int]) -> dict[str, int]:
    """Give INDB's IFCT-coded ingredients the composition of the curated SR Legacy food (source usda_sr_legacy;
    per_100g keeps `_mapped_from` for audit). Needs SR Legacy imported and INDB ingested."""
    fdc_ing = fdc_ingredient_map(cur, ["usda_sr_legacy"])
    stats = {"mapped": 0, "no_indb_ingredient": 0, "no_sr_composition": 0}
    with csv_path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            cur.execute("select ingredient_id from food_ingredients where source_food_code=%s "
                        "and ingredient_id is not null limit 1", (row["indb_code"],))
            target = cur.fetchone()
            sr_ing = fdc_ing.get(row["fdc_id"])
            if target is None:
                stats["no_indb_ingredient"] += 1
                continue
            if sr_ing is None:
                stats["no_sr_composition"] += 1
                continue
            cur.execute("select per_100g from ingredient_nutrients where ingredient_id=%s and source_id=%s",
                        (sr_ing, sources["usda_sr_legacy"]))
            per = dict(cur.fetchone()[0])
            per["_mapped_from"] = {"fdc_id": row["fdc_id"], "description": row["usda_description"],
                                   "indb_code": row["indb_code"], "note": row["note"] or None,
                                   "mapping": "data/indb_usda_gapfill.csv"}
            if target[0] == sr_ing:
                continue
            cur.execute(NUTRIENT_UPSERT, (target[0], sources["usda_sr_legacy"], row["fdc_id"], Jsonb(per)))
            stats["mapped"] += 1
    return stats


def download(cache: Path, kinds: list[str]) -> None:
    import httpx
    try:
        import truststore
        truststore.inject_into_ssl()
    except ImportError:
        pass
    cache.mkdir(parents=True, exist_ok=True)
    for kind in kinds:
        name = RELEASES[kind]
        if (cache / name).exists():
            print(f"  {name}: already downloaded")
            continue
        print(f"  downloading {name}.zip …", flush=True)
        with httpx.Client(timeout=600, follow_redirects=True) as client:
            r = client.get(f"{FDC_BASE}{name}.zip")
            r.raise_for_status()
        zipfile.ZipFile(io.BytesIO(r.content)).extractall(cache / name)


def main(a: argparse.Namespace) -> None:
    cache = Path(a.cache)
    if a.download or a.download_branded:
        download(cache, [k for k in ("foundation", "sr_legacy", "fndds") if a.download]
                 + (["branded"] if a.download_branded else []))
    dirs = {k: cache / RELEASES[k] for k in RELEASES}
    for kind, flag in (("foundation", a.foundation), ("sr_legacy", a.sr_legacy), ("fndds", a.fndds),
                       ("branded", a.branded)):
        if flag and not dirs[kind].exists():
            sys.exit(f"{dirs[kind]} not found: run with --download (or unzip {RELEASES[kind]}.zip there)")
    loaded = {}
    if a.foundation:
        loaded["foundation"] = load_foods(dirs["foundation"], "foundation")
    if a.sr_legacy:
        loaded["sr_legacy"] = load_foods(dirs["sr_legacy"], "sr_legacy")
    if a.fndds:
        loaded["fndds"] = load_fndds(dirs["fndds"])
    if a.branded:
        loaded["branded"] = load_branded(dirs["branded"], a.branded_limit)
    print("loaded:", {k: len(v) for k, v in loaded.items()})
    if a.dry_run:
        for kind, items in loaded.items():
            print(f"  {kind} sample:", {k: items[0][k] for k in ("fdc", "description", "per_100g")} if items else None)
        return
    url = get_settings().database_url
    if not url:
        sys.exit("DATABASE_URL is not set in backend/.env")
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        sources = source_ids(cur)
        for kind in ("foundation", "sr_legacy"):
            if kind in loaded:
                ids = sync_ingredients(cur, loaded[kind], sources[DATASET_CODE[kind]])
                print(f"  {kind}: {len(ids)} foods -> {len(set(ids.values()))} ingredients", flush=True)
        if "fndds" in loaded:
            ndb_map = ndb_to_fdc(dirs["sr_legacy"], dirs["foundation"]) if dirs["sr_legacy"].exists() else {}
            if not ndb_map:
                print("  fndds: SR Legacy CSVs not found; dishes import without recipes")
            print("  fndds:", sync_fndds(cur, loaded["fndds"], sources, ndb_map), flush=True)
        if "branded" in loaded:
            print("  branded products:", sync_branded(cur, loaded["branded"], sources["usda_branded"]))
        if a.gap_fill:
            print("  INDB gap-fill:", gap_fill(cur, Path(a.gap_fill), sources))
    print("Done. Next: python -m scripts.seed_nutrition_rules")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="python -m scripts.ingest_usda")
    ap.add_argument("--cache", default=str(ROOT / "data" / "usda"), help="folder holding the unzipped FDC releases")
    ap.add_argument("--download", action="store_true", help="fetch Foundation, SR Legacy and FNDDS")
    ap.add_argument("--download-branded", action="store_true", help="fetch Branded (~450 MB)")
    ap.add_argument("--foundation", action="store_true")
    ap.add_argument("--sr-legacy", action="store_true")
    ap.add_argument("--fndds", action="store_true")
    ap.add_argument("--branded", action="store_true")
    ap.add_argument("--branded-limit", type=int, default=None)
    ap.add_argument("--gap-fill", nargs="?", const=str(GAPFILL_CSV), default=None,
                    help=f"apply the INDB→USDA mapping (default {GAPFILL_CSV.name})")
    ap.add_argument("--dry-run", action="store_true")
    main(ap.parse_args())
