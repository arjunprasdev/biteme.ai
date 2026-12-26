from fastapi import APIRouter, Depends

from app.core.auth import CurrentUser, current_user
from app.core.errors import NotFound
from app.services.recommendation import presenter
from app.services.voice import orchestrator

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


@router.get("/{sid}")
def get(sid: str, voice: bool = False, speak: bool = False, voice_session_id: str | None = None,
        u: CurrentUser = Depends(current_user)):
    """UI: plain envelope. Voice (voice=true): attaches the session to a voice session and can speak it."""
    env = orchestrator.recommendation_turn(u.id, sid, voice_session_id, speak) if voice else presenter.envelope(u.id, sid)
    if not env:
        raise NotFound()
    return env
