"""Maps free-text dish names to the nutrition reference (INDB / demo), with explicit provenance.
Order of trust: restaurant-declared > INDB/demo reference > Sarvam-105B estimate (labelled)."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from rapidfuzz import fuzz

from app.db.repos import Repos
from app.domain.models import Candidate, DietPref, Nutrition
from app.providers.sarvam import SarvamClient
from app.services.nutrition.text import DAIRY, derive_diet, derive_tags, has_any, normalise

log = logging.getLogger("matcher")
MATCH_THRESHOLD = 0.58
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
        nutrition=food_nutrition(food), provenance="indb" if food.get("source") == "indb" else "demo",
        confidence=round(min(0.9, 0.55 + 0.4 * score), 2),
        diet=_candidate_diet(food, name or food["name"]),
        tags=sorted(set((food.get("tags") or []) + derive_tags(food["name"]) + derive_tags(name or ""))),
        category=food.get("category"))


async def best_match(repos: Repos, name: str) -> Match | None:
    q = normalise(name)
    if not q:
        return None
    rows = await repos.foods.search(q, limit=8)
    best: Match | None = None
    for r in rows:
        fuzzy = fuzz.token_set_ratio(q, r["name_norm"]) / 100
        alias = max((fuzz.token_set_ratio(q, a) / 100 for a in (r.get("aliases") or [])), default=0)
        score = max(0.5 * float(r.get("sim") or 0) + 0.5 * fuzzy, alias)
        if best is None or score > best.score:
            best = Match(r, round(score, 3))
    return best if best and best.score >= MATCH_THRESHOLD else None


ESTIMATE_SYSTEM = (
    "You estimate nutrition for Indian restaurant and home dishes. Return JSON {\"items\": [{\"name\": str, "
    "\"serving_desc\": str, \"serving_g\": number, \"kcal\": number, \"protein_g\": number, \"carbs_g\": number, "
    "\"fat_g\": number, \"fibre_g\": number, \"sugar_g\": number, \"sodium_mg\": number, \"sfa_g\": number}]} "
    "for one typical serving each, in the same order as given. Use typical Indian restaurant preparation. "
    "Numbers only, no ranges. If an item is not food, give zeros.")


async def estimate(sarvam: SarvamClient, names: list[str]) -> list[Candidate]:
    if not names:
        return []
    try:
        data = await sarvam.chat_json(ESTIMATE_SYSTEM, "Dishes:\n" + "\n".join(f"- {n}" for n in names[:25]))
        rows = data.get("items", []) if isinstance(data, dict) else data
    except Exception as e:  # noqa: BLE001
        log.warning("estimate failed", extra={"data": {"err": str(e)}})
        return []
    out = []
    for i, n in enumerate(names[:25]):
        r = rows[i] if i < len(rows) and isinstance(rows[i], dict) else None
        if not r or not float(r.get("kcal") or 0):
            continue
        nut = Nutrition(**{k: float(r.get(k) or 0) for k in Nutrition.model_fields})
        out.append(Candidate(ref=f"e{i}", name=n, nutrition=nut, provenance="estimate", confidence=0.4,
                             serving_g=float(r.get("serving_g") or 0) or None,
                             serving_desc=r.get("serving_desc") or "1 serving",
                             diet=derive_diet(n), tags=derive_tags(n)))
    return out
