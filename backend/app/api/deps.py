from __future__ import annotations

from fastapi import Depends, Request

from app.core.auth import current_user_id
from app.core.config import get_settings
from app.db.repos import Repos
from app.providers.sarvam import SarvamClient, get_sarvam


def repos_dep(request: Request) -> Repos:
    return request.app.state.repos


def sarvam_dep() -> SarvamClient:
    return get_sarvam()


def sarvam_optional() -> SarvamClient | None:
    """Text flows degrade to heuristics when Sarvam isn't configured (useful for local UI work)."""
    return get_sarvam() if get_settings().sarvam_api_key else None


UserId = Depends(current_user_id)
