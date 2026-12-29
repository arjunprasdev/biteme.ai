"""submit_food_record: verify, merge, compute and persist what the research agent submitted (B6).

Two record kinds (ARCHITECTURE-v3.1 §3.4 ladder rungs web_published and derived):

derived        3 drafted recipes (one serving, raw grams, ingredient ids from map_ingredients)
               → majority merge (an ingredient must appear in ≥ 2 drafts; grams = median)
               → each draft and the merge computed BY CODE from composition tables (compute.compute_lines)
               → verifier: drafts agree (kcal CV), coverage ≥ 85 %, name↔ingredient consistency,
                 kcal density within the family bounds, portion sanity, ≥ 1 trusted cited source
               → foods(source='derived') + recipes(origin='derived', servings=1, cooked_weight_g = serving_g).
               One serving is stored as ONE recipe, so the ingredient grams a user sees ARE the grams the
               numbers were computed from (acceptance: reference ingredients match the computed numbers).
web_published  a nutrition panel printed on a trusted brand/chain page. The worker re-reads the cited page
               (providers.web_fetch) and every claimed number must be printed there; then products(...).
               The model is a transcriber here; code is the verifier.

Rejected records are stored in research_submissions with their reasons (and returned to the agent so it can
fix and resubmit). No model-stated number is stored: drafted grams are recipe quantities (models may draft
recipes — invariant), every nutrient value is computed or page-verified.
"""
from __future__ import annotations

import json
import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb
from rapidfuzz import fuzz

from app.db.repos.food_graph import FoodGraphRepo
from app.providers.web_fetch import domain_of
from app.services.nutrition.classify import classify
from app.services.nutrition.compute import Line, choose_source, compute_lines, kcal_density_ok
from app.services.nutrition.rules import NUTRIENTS, family_value
from app.services.nutrition.text import norm, words

CHECKS_FILE = Path(__file__).resolve().parents[3] / "data" / "rules" / "research_checks_v1.json"
PANEL_KEYS = ("kcal", "protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g", "sodium_mg", "sfa_g")


@lru_cache
def checks() -> dict:
    return json.loads(CHECKS_FILE.read_text())


@dataclass
class Verdict:
    accepted: bool
    kind: str
    reasons: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    record: dict = field(default_factory=dict)
    computed: dict | None = None             # per serving, computed by code (dry runs / evals)
    food_id: int | None = None
    product_id: int | None = None
    recipe_id: int | None = None

    def public(self) -> dict:
        """What the agent sees: decision + reasons. Never echo numbers it could copy into prose."""
        return {"accepted": self.accepted, "kind": self.kind, "reasons": self.reasons, "notes": self.notes,
                "food_id": self.food_id, "product_id": self.product_id}


# ---------------------------------------------------------------- sources
def trusted(conn, url: str | None, region_key: str | None) -> dict | None:
    d = domain_of(url or "")
    if not d:
        return None
    parts = d.split(".")
    for i in range(len(parts) - 1):                     # sub.example.com → example.com
        row = FoodGraphRepo(conn).is_trusted_domain(".".join(parts[i:]), region_key)
        if row:
            return row
    return None


def _clean_sources(conn, sources: list[dict] | None, region_key: str | None) -> tuple[list[dict], list[str]]:
    keep, notes, seen = [], [], set()
    for s in sources or []:
        url = (s or {}).get("url")
        if not url or url in seen:
            continue
        seen.add(url)
        row = trusted(conn, url, region_key)
        if row is None:
            notes.append(f"untrusted_source_dropped:{domain_of(url) or url[:60]}")
            continue
        keep.append({"url": url, "title": (s.get("title") or row["domain"])[:200], "domain": row["domain"],
                     "category": row["category"], "region_key": row["region_key"]})
    return keep, notes


def _persist_sources(conn, sources: list[dict]) -> list[int]:
    repo = FoodGraphRepo(conn)
    return [repo.upsert_web_source(url=s["url"], title=s["title"], publisher=s["domain"],
                                   attribution=f"{s['title']} ({s['domain']})", region_key=s["region_key"])["id"]
            for s in sources]


# ---------------------------------------------------------------- composition
def composition(conn, ingredient_ids: list[int]) -> dict[int, tuple[dict | None, list[dict], str | None]]:
    """ingredient_id → (chosen per_100g, alternatives, source code) using SOURCE_PRECEDENCE."""
    by: dict[int, list[dict]] = {}
    for r in FoodGraphRepo(conn).ingredient_nutrients(list(set(ingredient_ids))):
        by.setdefault(r["ingredient_id"], []).append({"per_100g": r["per_100g"], "source_code": r["source_code_ds"]})
    out = {}
    for i in ingredient_ids:
        chosen, alts = choose_source(by.get(i, []))
        out[i] = (chosen["per_100g"] if chosen else None, [a["per_100g"] for a in alts],
                  chosen["source_code"] if chosen else None)
    return out


def compute_draft(conn, lines: list[dict]):
    comp = composition(conn, [int(l["ingredient_id"]) for l in lines])
    return compute_lines([Line(int(l["ingredient_id"]), l["name"], float(l["grams"]), comp[int(l["ingredient_id"])][0],
                               comp[int(l["ingredient_id"])][2], comp[int(l["ingredient_id"])][1],
                               float(l.get("mapping_confidence", 0.9)))
                          for l in lines])


# ---------------------------------------------------------------- derived
def _valid_lines(conn, lines: list[dict], reasons: list[str], tag: str) -> list[dict]:
    ck = checks()
    if not lines:
        reasons.append(f"{tag}:no_lines")
        return []
    if len(lines) > ck["max_lines"]:
        reasons.append(f"{tag}:too_many_lines")
    ids = []
    for l in lines:
        try:
            ids.append(int(l["ingredient_id"]))
        except (KeyError, TypeError, ValueError):
            reasons.append(f"{tag}:bad_ingredient_id")
            return []
    known = {r["id"]: r for r in FoodGraphRepo(conn).ingredients_by_ids(ids)}
    out = []
    for l in lines:
        i = int(l["ingredient_id"])
        ing = known.get(i)
        g = l.get("grams")
        if ing is None:
            reasons.append(f"{tag}:unknown_ingredient_id:{i}")
            continue
        if not isinstance(g, (int, float)) or not (ck["line_g"][0] <= float(g) <= ck["line_g"][1]):
            reasons.append(f"{tag}:grams_out_of_bounds:{l.get('name') or i}")
            continue
        names = [ing["canonical_name"], ing["name_norm"], *(ing.get("aliases") or [])]
        score = max(fuzz.token_set_ratio(norm(l.get("name") or ""), norm(n)) for n in names if n)
        if score < 60:
            reasons.append(f"{tag}:ingredient_name_mismatch:{(l.get('name') or '')[:40]}->{ing['canonical_name']}")
            continue
        out.append({"ingredient_id": i, "name": (l.get("name") or ing["canonical_name"])[:80],
                    "canonical_name": ing["canonical_name"], "grams": float(g),
                    "diet_flags": list(ing.get("diet_flags") or [])})
    return out


def merge_drafts(drafts: list[list[dict]], majority: int) -> list[dict]:
    """Ingredient kept when it appears in ≥ `majority` drafts; grams = median of the drafts that have it.
    Grams per draft are summed first (a draft may list the same ingredient twice)."""
    per: dict[int, list[float]] = {}
    names: dict[int, Counter] = {}
    meta: dict[int, dict] = {}
    for d in drafts:
        seen: dict[int, float] = {}
        for l in d:
            seen[l["ingredient_id"]] = seen.get(l["ingredient_id"], 0.0) + l["grams"]
            names.setdefault(l["ingredient_id"], Counter())[l["name"]] += 1
            meta[l["ingredient_id"]] = l
        for i, g in seen.items():
            per.setdefault(i, []).append(g)
    out = []
    for i, gs in per.items():
        if len(gs) >= majority:
            out.append({"ingredient_id": i, "name": names[i].most_common(1)[0][0],
                        "canonical_name": meta[i]["canonical_name"], "grams": round(statistics.median(gs), 1),
                        "present_in": len(gs), "diet_flags": meta[i]["diet_flags"]})
    return sorted(out, key=lambda x: -x["grams"])


def name_consistency(dish: str, merged: list[dict]) -> list[str]:
    table = {k: v for k, v in checks()["key_ingredients"].items() if not k.startswith("_")}
    have = " ".join(norm(x) for l in merged for x in (l["name"], l["canonical_name"]))
    have_words = f" {have} "
    missing = []
    for w in set(words(dish)):
        need = table.get(w)
        if need and not any(f" {norm(n)}" in have_words or norm(n) in have for n in need):
            missing.append(f"missing_key_ingredient:{w}")
    return sorted(missing)


def diet_of(merged: list[dict]) -> str | None:
    flags = [set(l.get("diet_flags") or []) for l in merged]
    if not flags or any(not f for f in flags):
        return None                                    # unknown for some ingredient → leave unset (conservative)
    if any(f & {"meat", "fish"} for f in flags):
        return "nonveg"
    if any("egg" in f for f in flags):
        return "eggetarian"
    if all("vegan" in f for f in flags):
        return "vegan"
    if all(f & {"veg", "vegan"} for f in flags):
        return "veg"
    return None


def _cooked_weight(drafts_raw: list[dict], raw_g: float) -> float:
    lo, hi = checks()["cooked_to_raw"]
    vals = [float(d["cooked_weight_g"]) for d in drafts_raw if isinstance(d.get("cooked_weight_g"), (int, float))]
    vals = [v for v in vals if lo * raw_g <= v <= hi * raw_g]
    return round(statistics.median(vals), 1) if vals else round(raw_g, 1)


def verify_derived(conn, dish: str, region_key: str | None, drafts_raw: list[dict], sources: list[dict] | None,
                   rules: dict) -> tuple[Verdict, list[dict]]:
    ck = checks()
    reasons: list[str] = []
    if len(drafts_raw or []) < ck["min_drafts"]:
        reasons.append(f"needs_{ck['min_drafts']}_drafts")
    drafts = [_valid_lines(conn, (d or {}).get("lines") or [], reasons, f"draft{i + 1}")
              for i, d in enumerate(drafts_raw or [])]
    drafts = [d for d in drafts if d]
    srcs, notes = _clean_sources(conn, sources, region_key)
    if not srcs:
        reasons.append("no_trusted_source")
    record: dict[str, Any] = {"drafts": len(drafts_raw or []), "sources": srcs}
    if len(drafts) < ck["min_drafts"]:
        return Verdict(False, "derived", sorted(set(reasons)), notes, record), srcs
    draft_kcal = [compute_draft(conn, d).totals.get("kcal") or 0.0 for d in drafts]
    mean = statistics.mean(draft_kcal)
    cv = statistics.pstdev(draft_kcal) / mean if mean else 1.0
    if cv > ck["max_draft_kcal_cv"]:
        reasons.append("drafts_disagree")
    merged = merge_drafts(drafts, ck["ingredient_majority"])
    if not merged:
        return Verdict(False, "derived", sorted(set(reasons + ["no_common_ingredients"])), notes, record), srcs
    c = compute_draft(conn, merged)
    raw_g = c.raw_weight_g
    cooked = _cooked_weight(drafts_raw, raw_g)
    cls = classify(dish)
    if c.coverage < ck["min_coverage"]:
        reasons.append("coverage_below_85pct")
    reasons += name_consistency(dish, merged)
    if not (ck["raw_total_g"][0] <= raw_g <= ck["raw_total_g"][1]):
        reasons.append("raw_weight_out_of_bounds")
    if not (ck["serving_g"][0] <= cooked <= ck["serving_g"][1]):
        reasons.append("portion_out_of_bounds")
    if c.totals.get("kcal") and kcal_density_ok(c.totals["kcal"], cooked,
                                                family_value(rules["density_bounds"], cls.family)) is False:
        reasons.append("kcal_density_out_of_bounds")
    record.update({"lines": [{k: l[k] for k in ("ingredient_id", "name", "canonical_name", "grams", "present_in")}
                             for l in merged],
                   "cooked_weight_g": cooked, "raw_weight_g": round(raw_g, 1), "coverage": round(c.coverage, 3),
                   "draft_kcal_cv": round(cv, 3), "family": cls.family, "unmapped": c.unmapped,
                   "diet": diet_of(merged), "ingredient_sources": c.sources})
    v = Verdict(not reasons, "derived", sorted(set(reasons)), notes, record,
                computed={k: c.totals.get(k) for k in NUTRIENTS})
    v.record["confidence"] = round(max(0.35, min(0.75, 0.75 - cv)) * min(1.0, c.coverage), 2)
    return v, srcs


def persist_derived(conn, dish: str, v: Verdict, srcs: list[dict], task_id) -> Verdict:
    repo = FoodGraphRepo(conn)
    n = norm(dish)
    cls = classify(dish)
    source_ids = _persist_sources(conn, srcs)
    r = v.record
    food = conn.execute("select * from public.foods where source = 'derived' and source_code = %s",
                        (f"derived:{n}",)).fetchone()
    if food is None:
        food = conn.execute(
            """insert into public.foods (source, source_code, name, name_norm, family, role, cuisine, diet,
                                         serving_g, serving_desc, source_id, confidence, attribution)
               values ('derived', %s, %s, %s, %s, %s, %s, %s, %s, '1 serving', %s, %s, %s) returning *""",
            (f"derived:{n}", dish.strip()[:120], n, cls.family, cls.role, cls.cuisine, r["diet"], r["cooked_weight_g"],
             source_ids[0], r["confidence"], "BiteMe.ai derived recipe (computed from INDB/USDA composition)")).fetchone()
    else:
        food = conn.execute(
            """update public.foods set serving_g = %s, family = coalesce(family, %s), diet = %s, source_id = %s,
                      confidence = %s, version = version + 1, updated_at = now() where id = %s returning *""",
            (r["cooked_weight_g"], cls.family, r["diet"], source_ids[0], r["confidence"], food["id"])).fetchone()
    rec = repo.save_recipe(food_id=food["id"], origin="derived",
                           lines=[{"ingredient_id": l["ingredient_id"], "raw_name": l["name"], "grams_raw": l["grams"],
                                   "mapping_confidence": 0.9} for l in r["lines"]],
                           servings=1, serving_g=r["cooked_weight_g"], cooked_weight_g=r["cooked_weight_g"],
                           confidence=r["confidence"], source_ids=source_ids, created_by_task=task_id)
    v.food_id, v.recipe_id = food["id"], rec["id"]
    return v


# ---------------------------------------------------------------- web_published


_NUMS = r"(\d+(?:[.,]\d+)?)"
_LABELS = {
    "kcal": r"energy|calories|calorie",
    "protein_g": r"protein",
    "carbs_g": r"total carbohydrates?|carbohydrates?|carbs",
    "fat_g": r"total fat|fat",
    "fibre_g": r"dietary fib(?:re|er)|fib(?:re|er)",
    "sugar_g": r"total sugars?|sugars?",
    "sodium_mg": r"sodium",
    "sfa_g": r"saturated fat|saturates|sfa",
    "serving_g": r"serving size|per serving|serving|portion|net (?:wt|weight)",
}
_NOT_BEFORE = {"fat_g": r"(?:saturated|trans|mono\w*|poly\w*|unsaturated)\s*$", "sugar_g": r"added\s*$"}
_UNIT_AFTER = {"kcal": r"\s*(?:kcal|calories|cal)\b", "serving_g": r"\s*(?:g|gm|gms|grams|ml)\b"}


def _f(x: str) -> float:
    return float(x.replace(",", "."))


def values_for(text: str, key: str) -> list[float]:
    """Numbers the page attributes to `key`: the first number within 40 chars after each label occurrence
    (skipping e.g. 'saturated fat' for total fat), plus unit-anchored numbers ('95 kcal', '150 ml').
    Column-oriented tables will not match - that is a false REJECT (dish stays provisional), never an accept."""
    out: list[float] = []
    for m in re.finditer(rf"\b(?:{_LABELS[key]})\b", text, re.I):
        neg = _NOT_BEFORE.get(key)
        if neg and re.search(neg, text[max(0, m.start() - 20):m.start()], re.I):
            continue
        n = re.search(_NUMS, text[m.end():m.end() + 40])
        if n:
            out.append(_f(n.group(1)))
    if key in _UNIT_AFTER:
        out += [_f(n.group(1)) for n in re.finditer(_NUMS + _UNIT_AFTER[key], text, re.I)]
    return out


def value_on_page(text: str, key: str, val: float) -> bool:
    return any(abs(p - float(val)) <= 0.05 for p in values_for(text, key))


def verify_panel(conn, dish: str, region_key: str | None, panel: dict, fetcher, rules: dict) -> tuple[Verdict, list[dict]]:
    ck = checks()
    reasons: list[str] = []
    url = (panel or {}).get("url")
    srcs, notes = _clean_sources(conn, [{"url": url, "title": panel.get("title")}] if url else [], region_key)
    if not srcs:
        return Verdict(False, "web_published", ["panel_source_not_trusted"], notes, {"url": url}), []
    if srcs[0]["category"] not in ("brand", "chain_menu", "public_database"):
        reasons.append("panel_source_must_be_brand_or_chain")
    claimed = {k: panel.get(k) for k in (*PANEL_KEYS, "serving_g") if isinstance(panel.get(k), (int, float))}
    if "kcal" not in claimed:
        reasons.append("panel_missing_kcal")
    page = None
    if fetcher is None:
        reasons.append("panel_unverifiable:no_fetcher")
    else:
        try:
            final, text = fetcher.text(url, allow=lambda d: trusted(conn, f"https://{d}/", region_key) is not None)
        except Exception as e:                      # noqa: BLE001 - unreachable page = not verified
            final, text = None, ""
            notes.append(f"fetch_error:{type(e).__name__}")
        if not text:
            reasons.append("panel_page_unreadable")
        elif final and trusted(conn, f"https://{final}/", region_key) is None:
            reasons.append("panel_redirected_off_allowlist")
        else:
            page = text
    if page is not None:
        for k, val in claimed.items():
            if not value_on_page(page, k, val):
                reasons.append(f"panel_value_not_on_page:{k}")
    sg = claimed.get("serving_g")
    if sg is not None and not (ck["panel_serving_g"][0] <= sg <= ck["panel_serving_g"][1]):
        reasons.append("portion_out_of_bounds")
    cls = classify(dish)
    if sg and claimed.get("kcal") and kcal_density_ok(claimed["kcal"], sg,
                                                    family_value(rules["density_bounds"], cls.family)) is False:
        reasons.append("kcal_density_out_of_bounds")
    record = {"url": url, "sources": srcs, "brand": (panel.get("brand") or srcs[0]["domain"])[:80],
              "serving_desc": (panel.get("serving_desc") or "1 serving")[:60], "serving_g": sg,
              "verified_values": claimed if not reasons else {}, "family": cls.family}
    return Verdict(not reasons, "web_published", sorted(set(reasons)), notes, record,
                   computed={k: claimed.get(k) for k in PANEL_KEYS} if not reasons else None), srcs


def persist_panel(conn, dish: str, v: Verdict, srcs: list[dict]) -> Verdict:
    sid = _persist_sources(conn, srcs)[0]
    r = v.record
    per_serving = {k: r["verified_values"].get(k) for k in PANEL_KEYS if r["verified_values"].get(k) is not None}
    per_100 = ({k: round(val * 100 / r["serving_g"], 2) for k, val in per_serving.items()} if r["serving_g"] else {})
    n = norm(dish)
    region = srcs[0]["region_key"]
    row = conn.execute("select id from public.products where name_norm = %s and source_id = %s", (n, sid)).fetchone()
    if row:
        row = conn.execute(
            """update public.products set per_serving = %s, per_100g = %s, serving_g = %s, serving_desc = %s,
                      brand = %s, region_key = %s where id = %s returning id""",
            (Jsonb(per_serving), Jsonb(per_100), r["serving_g"], r["serving_desc"], r["brand"], region, row["id"])).fetchone()
    else:
        row = conn.execute(
            """insert into public.products (brand, name, name_norm, serving_desc, serving_g, per_serving, per_100g,
                                            source_id, region_key)
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s) returning id""",
            (r["brand"], dish.strip()[:120], n, r["serving_desc"], r["serving_g"], Jsonb(per_serving),
             Jsonb(per_100), sid, region)).fetchone()
    v.product_id = row["id"]
    return v


# ---------------------------------------------------------------- audit
def log_submission(conn, *, task_id, dish: str, region_key: str | None, v: Verdict, agent_version: str | None) -> None:
    conn.execute(
        """insert into public.research_submissions (task_id, dish, dish_norm, region_key, kind, outcome, reasons,
                                                     record, food_id, product_id, agent_version)
           values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (task_id, dish[:120], norm(dish), region_key, v.kind, "accepted" if v.accepted else "rejected",
         Jsonb(v.reasons + v.notes), Jsonb(v.record), v.food_id, v.product_id, agent_version))
