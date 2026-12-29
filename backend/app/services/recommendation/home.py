"""Home-meal recommendations: "I feel like rajma chawal", "what can I make with paneer and capsicum?",
or "suggest dinner". Same context + ranking engine as the restaurant flow; home-specific tweaks."""
from __future__ import annotations

import logging

from pydantic import BaseModel

from app.db.repos import Repos
from app.domain.models import Candidate, Envelope
from app.providers.sarvam import SarvamClient
from app.services.habit.context import UserContext, build_context
from app.services.nutrition.matcher import best_match, estimate, food_to_candidate
from app.services.nutrition.text import normalise
from app.services.recommendation.engine import GOAL_WORD
from app.services.recommendation.service import recommend_and_persist

log = logging.getLogger("home")


class HomeRequest(BaseModel):
    text: str | None = None
    dishes: list[str] = []
    ingredients: list[str] = []
    slot: str | None = None
    quick: bool = False


PARSE_SYSTEM = (
    "A user tells a home-cooking assistant what they want to eat. Return JSON {\"intent\": \"craving\"|\"suggest\", "
    "\"dishes\": [the exact dish names they used, transliterated to Latin script if needed], "
    "\"ingredients\": [the exact ingredient names they used, transliterated to Latin script if needed], "
    "\"constraints\": [e.g. quick, light, no-onion-garlic]}. Never translate a dish or ingredient into a different "
    "food name (for example, keep 'daal' as 'daal', not 'lentils'). Use intent=suggest when they ask for ideas.")

PROPOSE_SYSTEM = (
    "You help a person decide what to eat next. Return JSON {\"dishes\": [8 common dish names in English]} that fit the "
    "user's request, diet and health goal. Include relevant regional or international dishes even without a database entry. Consider the actual pantry, request, time, remaining budget and observed habits together. Respect allergies and avoided foods; never claim a dish is allergen-safe.")


async def parse_request(sarvam: SarvamClient | None, req: HomeRequest) -> dict:
    out: dict = {"intent": "craving" if req.dishes else "suggest", "dishes": list(req.dishes),
           "ingredients": list(req.ingredients), "constraints": ["quick"] if req.quick else []}
    if req.text and sarvam is not None:
        try:
            d = await sarvam.chat_json(PARSE_SYSTEM, req.text, max_tokens=400)
            out["intent"] = d.get("intent") or out["intent"]
            out["dishes"] += [x for x in d.get("dishes", []) if isinstance(x, str)]
            out["ingredients"] += [x for x in d.get("ingredients", []) if isinstance(x, str)]
            out["constraints"] += [x for x in d.get("constraints", []) if isinstance(x, str)]
        except Exception as e:  # noqa: BLE001
            log.warning("home parse failed", extra={"data": {"err": str(e)}})
            out["dishes"].append(req.text)
    elif req.text:
        out["dishes"] += [t.strip() for t in req.text.split(",") if t.strip()]
    if out["dishes"]:
        out["intent"] = "craving" if out["intent"] != "suggest" else "suggest"
    return out


async def meal_options(repos: Repos, sarvam: SarvamClient | None, ctx: UserContext,
                       req: HomeRequest) -> tuple[list[Candidate], dict, list[str]]:
    parsed = await parse_request(sarvam, req)
    cands: list[Candidate] = []
    seen: set[str] = set()
    requested: list[str] = []

    def add(c: Candidate) -> None:
        k = normalise(c.name)
        if k not in seen:
            seen.add(k)
            cands.append(c)

    for d in parsed["dishes"][:3]:
        m = await best_match(repos, d)
        if m:
            add(food_to_candidate(m.food, score=m.score))
            requested.append(m.food["name"])
            if m.food.get("category"):
                for f in await repos.foods.by_category(m.food["category"], exclude_ids=[m.food["id"]], limit=8,
                                                       region_state=ctx.profile.get("region_state")):
                    add(food_to_candidate(f))
        else:
            requested.append(d)
    if parsed["ingredients"]:
        toks = [normalise(i) for i in parsed["ingredients"] if normalise(i)]
        for f in await repos.foods.by_tokens(toks, limit=15):
            add(food_to_candidate(f))

    if sarvam is not None:
        ask = (f"Request: {req.text or ', '.join(parsed['dishes'] + parsed['ingredients']) or 'suggest a meal'}\n"
               f"Meal: {ctx.slot}\nDiet: {ctx.profile.get('diet_pref')}\nGoal: {GOAL_WORD.get(ctx.goal_type)}\n"
               f"Meal budget: about {ctx.meal_budget_kcal} kcal. Remaining today: {ctx.remaining}.\n"
               f"Allergies: {ctx.profile.get('allergies') or []}. Avoid: {ctx.profile.get('avoided_foods') or []}.\n"
               f"Active habit nudges: {ctx.nudges}. Pantry: {parsed['ingredients']}.\n"
               f"Preferred cuisines: {', '.join(ctx.profile.get('cuisines') or [])}\n"
               f"Region: {ctx.profile.get('region_state') or 'India'}\nConstraints: {', '.join(parsed['constraints']) or 'none'}\n"
               f"They often eat: {', '.join(ctx.habit_stats.get('top_foods', [])[:4]) or 'unknown'}")
        try:
            d = await sarvam.chat_json(PROPOSE_SYSTEM, ask, max_tokens=400)
            names = [x for x in d.get("dishes", []) if isinstance(x, str)][:8]
        except Exception as e:  # noqa: BLE001
            log.warning("propose failed", extra={"data": {"err": str(e)}})
            names = []
        missing = []
        for n in names:
            m = await best_match(repos, n)
            if m:
                add(food_to_candidate(m.food, name=n, score=m.score))
            else:
                missing.append(n)
        for missing_name in [r for r in requested if normalise(r) not in seen]:
            missing.append(missing_name)
        for candidate in await estimate(sarvam, missing):
            add(candidate)

    if not cands and not requested and not parsed["ingredients"]:
        for food in await repos.foods.for_discovery():
            add(food_to_candidate(food))

    return cands, parsed, requested


async def home_recommend(repos: Repos, sarvam: SarvamClient | None, user_id: str, req: HomeRequest) -> Envelope:
    ctx = await build_context(repos, user_id, slot=req.slot)
    cands, parsed, requested = await meal_options(repos, sarvam, ctx, req)
    if parsed["intent"] == "craving" and requested:
        headline = f"Making {requested[0]}? Here's how it fits today"
    else:
        headline = f"{ctx.slot.capitalize()} ideas for home"
    env = await recommend_and_persist(repos, ctx, kind="home", candidates=cands,
                                      input_={"request": req.model_dump(), "parsed": parsed}, headline=headline)
    env.context["requested"] = requested
    return env
