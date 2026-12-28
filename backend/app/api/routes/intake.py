from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import UserId, repos_dep, sarvam_optional
from app.domain.models import MealLogIn
from app.services.intake import service
from app.services.intake.parser import parse_meal_text
from app.services.timeutil import local_date, utcnow

router = APIRouter(tags=["intake"])


class ParseIn(BaseModel):
    text: str = Field(min_length=1, max_length=600)


@router.get("/intake/today")
async def today(day: date | None = Query(default=None, alias="date"), user_id: str = UserId, repos=Depends(repos_dep)):
    return await service.today(repos, user_id, day=day)


@router.post("/intake/parse")
async def parse(body: ParseIn, user_id: str = UserId, repos=Depends(repos_dep), sarvam=Depends(sarvam_optional)):
    items, slot = await parse_meal_text(repos, sarvam, body.text)
    return {"items": [i.model_dump() for i in items], "slot": slot}


@router.post("/meals", status_code=201)
async def create_meal(body: MealLogIn, user_id: str = UserId, repos=Depends(repos_dep)):
    res = await service.log_meal(repos, user_id, body)
    return {**res, "today": await service.today(repos, user_id)}


@router.delete("/meals/{meal_id}")
async def delete_meal(meal_id: str, user_id: str = UserId, repos=Depends(repos_dep)):
    await service.delete_meal(repos, user_id, meal_id)
    return {"ok": True}


@router.get("/meals")
async def list_meals(days: int = Query(default=7, ge=1, le=3650), user_id: str = UserId, repos=Depends(repos_dep)):
    profile = await repos.users.get_profile(user_id) or {}
    to = local_date(utcnow(), profile.get("timezone"))
    return await repos.meals.list_range(user_id, to - timedelta(days=days - 1), to)
