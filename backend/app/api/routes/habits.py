from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import UserId, repos_dep
from app.services.habit.context import rebuild_habit_profile

router = APIRouter(prefix="/habits", tags=["habits"])


@router.get("")
async def get_habits(user_id: str = UserId, repos=Depends(repos_dep)):
    h = await repos.habits.get(user_id)
    return h or await rebuild_habit_profile(repos, user_id)


@router.post("/rebuild")
async def rebuild(user_id: str = UserId, repos=Depends(repos_dep)):
    return await rebuild_habit_profile(repos, user_id)
