"""Maps free-text dish names to the nutrition reference (INDB / demo), with explicit provenance.
Order of trust: restaurant-declared > INDB/demo reference > Sarvam-105B estimate (labelled)."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from rapidfuzz import fuzz

from app.db.repos import Repos
from app.domain.models import Candidate, Nutrition
from app.providers.sarvam import SarvamClient
from app.services.nutrition.text import derive_diet, derive_tags, normalise

log = logging.getLogger("matcher")
MATCH_THRESHOLD = 0.58
DEFAULT_SERVING_G = 150.0


@dataclass
class Match:
    food: dict
    score: float


def food_nutrition(food: dict, grams: float | None = None) -> Nutrition:
    g = float(grams or food.get("serving_g") or DEFAULT_SERVING_G)
    f = g / 100.0

    def v(k: str, scale: float = 1.0) -> float:
        x = food.get(k)
        return round(float(x) * f * scale, 1) if x is not None else 0.0

    return Nutrition(kcal=v("kcal_100"), protein_g=v("protein_100"), carbs_g=v("carbs_100"), fat_g=v("fat_100"),
                     fibre_g=v("fibre_100"), sugar_g=v("sugar_100"), sodium_mg=v("sodium_100"), sfa_g=v("sfa_100"))


DIET_STRICTNESS = {"eggetarian": 1, "nonveg": 2}


def _candidate_diet(food: dict, name: str) -> str:
    """A fuzzy match can map "Chicken Tikka" onto "Paneer Tikka"; the dish as named must never look more
    permissive than its words say. derive_diet only positively detects egg/meat, so only those escalate."""
    ref = food.get("diet") or derive_diet(food["name"])
    named = derive_diet(name)
    return named if DIET_STRICTNESS.get(named, 0) > DIET_STRICTNESS.get(ref, 0) else ref


def food_to_candidate(food: dict, *, ref: str | None = None, name: str | None = None, score: float = 1.0) -> Candidate:
    return Candidate(
        ref=ref or f"f{food['id']}", name=name or food["name"], food_id=food["id"],
        serving_g=float(food.get("serving_g") or DEFAULT_SERVING_G),
        serving_desc=food.get("serving_desc") or f"{int(float(food.get('serving_g') or DEFAULT_SERVING_G))} g",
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
