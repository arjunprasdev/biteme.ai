from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator

from app.api.deps import UserId, repos_dep
from app.core.config import get_settings
from app.core.errors import AppError
from app.domain.models import GoalType, Slot, Targets
from app.services.habit.targets import compute_targets, energy_floor

router = APIRouter(prefix="/me", tags=["profile"])
MIN_AGE = 18


class ProfileIn(BaseModel):
    display_name: str | None = Field(default=None, max_length=60)
    sex: Literal["female", "male", "other"] | None = None
    birth_year: int | None = Field(default=None, ge=1920)
    height_cm: float | None = Field(default=None, ge=90, le=250)
    weight_kg: float | None = Field(default=None, ge=25, le=300)
    activity_level: Literal["sedentary", "light", "moderate", "active"] | None = None
    diet_pref: Literal["veg", "eggetarian", "nonveg", "vegan", "jain"] | None = None
    allergies: list[str] | None = None
    history_consent: bool | None = None
    avoided_foods: list[Annotated[str, Field(min_length=1, max_length=60)]] | None = Field(default=None, max_length=32)
    cuisines: list[Annotated[str, Field(min_length=1, max_length=60)]] | None = Field(default=None, max_length=16)
    meal_times: dict[Slot, Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]] | None = None
    conditions: list[str] | None = None
    region_state: str | None = None
    preferred_language: str | None = None
    timezone: str | None = None
    quiet_start: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    quiet_end: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    goal_type: GoalType | None = None
    complete_onboarding: bool = False

    @field_validator("birth_year")
    @classmethod
    def adults_only(cls, v: int | None) -> int | None:
        if v is not None and v > date.today().year - MIN_AGE:
            raise ValueError(f"BiteMe.ai is for adults ({MIN_AGE}+).")
        return v


async def _me(repos, user_id: str) -> dict:
    profile = await repos.users.get_profile(user_id)
    goal = await repos.users.get_active_goal(user_id)
    return {"user_id": user_id, "profile": profile, "goal": goal,
            "push_public_key": get_settings().vapid_public_key or None}


@router.get("")
async def get_me(user_id: str = UserId, repos=Depends(repos_dep)):
    return await _me(repos, user_id)


@router.put("/profile")
async def put_profile(body: ProfileIn, user_id: str = UserId, repos=Depends(repos_dep)):
    data = body.model_dump(exclude_none=True, exclude={"goal_type", "complete_onboarding"})
    profile = await repos.users.upsert_profile(user_id, data, mark_onboarded=body.complete_onboarding)
    current = await repos.users.get_active_goal(user_id)
    goal_type = body.goal_type or (current or {}).get("type")
    if goal_type and (body.goal_type or any(k in data for k in ("weight_kg", "height_cm", "birth_year", "sex",
                                                                 "activity_level"))):
        targets = compute_targets(profile, goal_type).model_dump()
        await repos.users.set_goal(user_id, goal_type, targets)
        await repos.users.add_event(user_id, "goal_changed", {"type": goal_type})
    return await _me(repos, user_id)


class TargetEdits(BaseModel):
    kcal: float = Field(gt=0, allow_inf_nan=False)
    protein_g: float = Field(gt=0, allow_inf_nan=False)
    carbs_g: float = Field(gt=0, allow_inf_nan=False)
    fat_g: float = Field(gt=0, allow_inf_nan=False)
    fibre_g: float = Field(gt=0, allow_inf_nan=False)


@router.put("/targets", response_model=Targets)
async def adjust_targets(body: TargetEdits, user_id: str = UserId, repos=Depends(repos_dep)):
    profile = await repos.users.get_profile(user_id) or {}
    goal = await repos.users.get_active_goal(user_id)
    if not goal:
        raise AppError("Choose a goal before adjusting targets.")
    floor = energy_floor(profile)
    if body.kcal < floor:
        raise AppError(f"Your daily energy target must be at least {floor} kcal.")
    targets = Targets(**{**goal["targets"], **body.model_dump()})
    await repos.users.set_goal(user_id, goal["type"], targets.model_dump())
    return targets
