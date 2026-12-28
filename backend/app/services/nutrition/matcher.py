"""Maps free-text dish names to the nutrition reference (INDB / demo), with explicit provenance.
Order of trust: restaurant-declared > INDB/demo reference > Sarvam-105B estimate (labelled)."""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import get_args

from rapidfuzz import fuzz

from app.db.repos import Repos
from app.domain.models import Candidate, DietPref, Nutrition, Provenance
from app.providers.sarvam import SarvamClient
from app.services.nutrition.text import DAIRY, derive_diet, derive_tags, has_any, normalise

log = logging.getLogger("matcher")
MATCH_THRESHOLD = 0.84
DEFAULT_SERVING_G = 150.0


@dataclass
class Match:
    food: dict
    score: float


def food_nutrition(food: dict, grams: float | None = None) -> Nutrition:
    serving_g = float(food.get("serving_g") or DEFAULT_SERVING_G)
    requested_g = float(grams) if grams is not None else None

    def v(key: str) -> float:
        per_100 = food.get(f"{key}_100")
        per_serving = food.get(f"{key}_serving")
        if requested_g is None:
            amount = per_serving if per_serving is not None else (
                float(per_100) * serving_g / 100 if per_100 is not None else 0
            )
        elif per_100 is not None:
            amount = float(per_100) * requested_g / 100
        elif per_serving is not None:
            amount = float(per_serving) * requested_g / serving_g
        else:
            amount = 0
        return round(float(amount), 1)

    return Nutrition(kcal=v("kcal"), protein_g=v("protein"), carbs_g=v("carbs"), fat_g=v("fat"),
                     fibre_g=v("fibre"), sugar_g=v("sugar"), sodium_mg=v("sodium"), sfa_g=v("sfa"))


DIET_STRICTNESS = {"eggetarian": 1, "nonveg": 2}
JAIN_EXCLUDED = ("onion", "garlic", "potato", "aloo", "carrot", "beetroot", "radish", "ginger", "kanda")
# Equal-score matches prefer the Indian reference, then USDA, then labelled placeholders.
SOURCE_RANK = {"indb": 0, "usda": 1, "user": 2, "demo": 3, "estimate": 4}


def food_provenance(food: dict) -> Provenance:
    """A dish's provenance is its dataset (foods.source is a subset of Provenance)."""
    source = food.get("source")
    return source if source in get_args(Provenance) else "demo"


def _candidate_diet(food: dict, name: str) -> DietPref:
    """A fuzzy match can map "Chicken Tikka" onto "Paneer Tikka" or "Butter Roti" onto a vegan Chapati; the dish as
    named must never look more permissive than its words say."""
    ref = food.get("diet") or derive_diet(food["name"])
    named = derive_diet(name)
    if DIET_STRICTNESS.get(named, 0) > DIET_STRICTNESS.get(ref, 0):
        return named
    words = normalise(name)
    if ref == "vegan" and has_any(words, DAIRY):
        return "veg"
    if ref == "jain" and has_any(words, JAIN_EXCLUDED):
        return "veg"
    return ref


def food_to_candidate(food: dict, *, ref: str | None = None, name: str | None = None, score: float = 1.0) -> Candidate:
    serving_g = float(food["serving_g"]) if food.get("serving_g") is not None else None
    return Candidate(
        matched_name=food["name"], ref=ref or f"f{food['id']}", name=name or food["name"], food_id=food["id"],
        serving_g=serving_g,
        serving_desc=food.get("serving_desc") or (f"{int(serving_g)} g" if serving_g is not None else "1 serving"),
        nutrition=food_nutrition(food), provenance=food_provenance(food),
        confidence=round(min(0.9, 0.55 + 0.4 * score), 2),
        diet=_candidate_diet(food, name or food["name"]),
        tags=sorted(set((food.get("tags") or []) + derive_tags(food["name"]) + derive_tags(name or ""))),
        category=food.get("category"))


async def best_match(repos: Repos, name: str) -> Match | None:
    q = normalise(name)
    if not q:
        return None
    rows = await repos.foods.search(q, limit=12)
    best: Match | None = None
    best_key: tuple | None = None
    for r in rows:
        # A shared ingredient alone does not identify a prepared dish ("rice" vs "fried rice").
        labels = [r["name_norm"], *(r.get("aliases") or [])]
        score = max(fuzz.token_sort_ratio(q, normalise(label)) / 100 for label in labels)
        key = (-score, SOURCE_RANK.get(r.get("source"), 9), len(r.get("name") or ""))
        if best_key is None or key < best_key:
            best, best_key = Match(r, round(score, 3)), key
    return best if best and best.score >= MATCH_THRESHOLD else None


ESTIMATE_SYSTEM = (
    "Estimate nutrition for named regional and international dishes. Copy each input dish name exactly. Include likely ingredients and common allergens as English names in an ingredients array; these are estimates, not verified ingredients. Return JSON {\"items\": [{\"name\": str, "
    "\"serving_desc\": str, \"serving_g\": number, \"kcal\": number, \"protein_g\": number, \"carbs_g\": number, "
    "\"fat_g\": number, \"fibre_g\": number, \"sugar_g\": number, \"sodium_mg\": number, \"sfa_g\": number}]} "
    "for one typical serving each, in the same order as given. Use the named preparation and an ordinary serving; do not substitute a familiar dish. "
    "Numbers only, no ranges. If an item is not food, give zeros.")


async def estimate(sarvam: SarvamClient, names: list[str]) -> list[Candidate]:
    unique = list(dict.fromkeys(names))
    out: list[Candidate] = []
    for start in range(0, len(unique), 10):
        batch = unique[start:start + 10]
        try:
            data = await sarvam.chat_json(ESTIMATE_SYSTEM, "Dishes:\n" + "\n".join(batch), max_tokens=2400)
            rows = data.get("items", []) if isinstance(data, dict) else data
            by_name = {str(r.get("name", "")).strip().casefold(): r for r in rows if isinstance(r, dict)}
        except Exception as exc:
            log.warning("estimate unavailable", extra={"data": {"err": str(exc)}})
            continue
        for name in batch:
            row = by_name.get(name.strip().casefold())
            if not row:
                continue
            try:
                values = {k: float(row.get(k) or 0) for k in Nutrition.model_fields}
                grams = float(row.get("serving_g") or 0)
                if (not values["kcal"] or not all(math.isfinite(v) and v >= 0 for v in (*values.values(), grams))):
                    continue
                ingredients = row.get("ingredients", [])
                ingredients = [v for v in ingredients if isinstance(v, str)] if isinstance(ingredients, list) else []
                description = " ".join([name, *ingredients])
                candidate = Candidate(ref=f"e{len(out)}", name=name, nutrition=Nutrition(**values),
                                      provenance="estimate", confidence=0.4, serving_g=grams or None,
                                      serving_desc=row.get("serving_desc") or "1 serving",
                                      diet=derive_diet(description), tags=derive_tags(name), likely_ingredients=ingredients)
            except (ValueError, TypeError, OverflowError):
                continue
            out.append(candidate)
    return out
