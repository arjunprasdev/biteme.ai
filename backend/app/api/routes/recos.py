from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.deps import UserId, repos_dep, sarvam_optional
from app.api.routes.reminders import Saved
from app.core.errors import AppError, NotFound
from app.domain.models import Envelope
from app.services.habit.context import build_context
from app.services.nutrition.matcher import food_to_candidate
from app.services.recommendation.engine import rank
from app.services.recommendation.home import HomeRequest, home_recommend
from app.services.recommendation.service import rank_input, recommend_and_persist, summary_for

router = APIRouter(tags=["recommendations"])


@router.post("/home-recommendations")
async def home(body: HomeRequest, user_id: str = UserId, repos=Depends(repos_dep), sarvam=Depends(sarvam_optional)):
    return await home_recommend(repos, sarvam, user_id, body)


@router.get("/recommendations/{session_id}")
async def get_reco(session_id: str, user_id: str = UserId, repos=Depends(repos_dep)):
    s = await repos.recos.get_session(user_id, session_id)
    if not s or not s.get("envelope"):
        raise NotFound("Recommendation not found")
    return s["envelope"]


class HomeChoice(BaseModel):
    food_id: int = Field(gt=0)


@router.get("/home-preview", response_model=Envelope)
async def preview(user_id: str = UserId, repos=Depends(repos_dep)):
    """Read-only: opening Home must not create a session, log, or reminder."""
    ctx = await build_context(repos, user_id)
    candidates = [food_to_candidate(food) for food in await repos.foods.for_discovery()]
    tiers, excluded = rank(candidates, rank_input(ctx, "home"))
    return Envelope(kind="home", headline=f"Ideas for {ctx.slot}", summary=summary_for(ctx, "home"),
                    tiers=tiers, excluded=excluded, context={"slot": ctx.slot})


@router.post("/home-choice", response_model=Saved)
async def home_choice(body: HomeChoice, user_id: str = UserId, repos=Depends(repos_dep)):
    foods = await repos.foods.by_ids([body.food_id])
    if not foods:
        raise NotFound("Food no longer available")
    ctx = await build_context(repos, user_id)
    env = await recommend_and_persist(repos, ctx, kind="home", candidates=[food_to_candidate(foods[0])],
                                      input_={"food_id": body.food_id}, headline="Your choice")
    picks = [item for group in env.tiers.values() for item in group]
    if not picks or not env.followup:
        raise AppError("This dish no longer fits your preferences.", status=409)
    if not await repos.reminders.choose(user_id, env.followup["reminder_id"], picks[0].id):
        raise AppError("Please try choosing again.", status=409)
    return Saved(ok=True)


class IngredientLine(BaseModel):
    ingredient: str
    grams: float | None = None


class RecipeReference(BaseModel):
    name: str
    serving_g: float | None = None
    ingredients: list[IngredientLine]


@router.get("/foods/{food_id}/reference", response_model=RecipeReference)
async def recipe_reference(food_id: int, user_id: str = UserId, repos=Depends(repos_dep)):
    foods = await repos.foods.by_ids([food_id])
    if not foods:
        raise NotFound("Reference not found")
    return RecipeReference(name=foods[0]["name"], serving_g=foods[0].get("serving_g"),
                           ingredients=await repos.foods.recipe_ingredients(food_id))
