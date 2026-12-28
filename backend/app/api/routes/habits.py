from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import UserId, repos_dep
from app.core.errors import NotFound
from app.services.habit.context import rebuild_habit_profile

router = APIRouter(prefix="/habits", tags=["habits"])


@router.get("")
async def get_habits(user_id: str = UserId, repos=Depends(repos_dep)):
    h = await repos.habits.get(user_id)
    h = h or await rebuild_habit_profile(repos, user_id)
    return {**h, "insights": [{**i, "accurate": (h.get("feedback") or {}).get(i["id"])}
                              for i in h["insights"]]}


@router.post("/rebuild")
async def rebuild(user_id: str = UserId, repos=Depends(repos_dep)):
    return await rebuild_habit_profile(repos, user_id)


class FeedbackIn(BaseModel):
    accurate: bool


class FeedbackSaved(BaseModel):
    ok: bool


@router.put("/{insight_id}/feedback", response_model=FeedbackSaved)
async def feedback(insight_id: str, body: FeedbackIn, user_id: str = UserId, repos=Depends(repos_dep)):
    if not await repos.habits.feedback(user_id, insight_id, body.accurate):
        raise NotFound("Pattern not found")
    return FeedbackSaved(ok=True)
