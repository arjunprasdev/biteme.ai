from __future__ import annotations

from datetime import timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import UserId, repos_dep
from app.core.config import get_settings
from app.core.errors import AppError
from app.domain.models import MealItemIn, MealLogIn, Slot
from app.services.intake import service
from app.services.timeutil import utcnow

router = APIRouter(prefix="/reminders", tags=["reminders"])


class ChoiceIn(BaseModel):
    item_id: UUID


class Saved(BaseModel):
    ok: bool


@router.put("/{rid}/choice", response_model=Saved)
async def choose(rid: UUID, body: ChoiceIn, user_id: str = UserId, repos=Depends(repos_dep)):
    if not await repos.reminders.choose(user_id, str(rid), str(body.item_id)):
        raise AppError("This choice is no longer available.", status=409)
    return Saved(ok=True)


class AnswerIn(BaseModel):
    slot: Slot
    location: str = "restaurant"
    items: list[MealItemIn]


class DismissIn(BaseModel):
    skipped_meal: bool = False


@router.get("/{rid}")
async def detail(rid: str, user_id: str = UserId, repos=Depends(repos_dep)):
    return await service.reminder_detail(repos, user_id, rid)


@router.post("/{rid}/answer")
async def answer(rid: str, body: AnswerIn, user_id: str = UserId, repos=Depends(repos_dep)):
    r = await service.reminder_detail(repos, user_id, rid)
    if not r["answerable"]:
        raise AppError("This follow-up was already answered.", code="already_answered", status=409)
    location: Literal["restaurant", "home", "other"] = "restaurant" if body.location == "restaurant" else "home" if body.location == "home" else "other"
    log = MealLogIn(slot=body.slot, location=location,
                    source="followup", reco_session_id=r.get("session_id"), reminder_id=rid, items=body.items)
    res = await service.log_meal(repos, user_id, log)
    return {**res, "today": await service.today(repos, user_id)}


@router.post("/{rid}/dismiss")
async def dismiss(rid: str, body: DismissIn, user_id: str = UserId, repos=Depends(repos_dep)):
    await service.dismiss_reminder(repos, user_id, rid, skipped_meal=body.skipped_meal)
    return {"ok": True}


@router.post("/test/followup")
async def test_followup(user_id: str = UserId, repos=Depends(repos_dep)):
    """Demo helper: make the most recent recommendation's follow-up due in ~20 seconds."""
    if get_settings().app_env == "prod":
        raise AppError("Disabled in prod", status=403)
    now = utcnow()
    upcoming = await repos.reminders.upcoming_for_user(user_id, now)
    if not upcoming:
        raise AppError("No scheduled follow-up. Get a recommendation first.", code="no_followup", status=404)
    rid = upcoming[0]["id"]
    await repos.reminders.reschedule(user_id, rid, now + timedelta(seconds=20))
    return {"reminder_id": rid, "due_in_sec": 20}
