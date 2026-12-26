from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import UserId, repos_dep, sarvam_optional
from app.core.errors import NotFound
from app.services.recommendation.home import HomeRequest, home_recommend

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
