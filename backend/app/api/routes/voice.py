from fastapi import APIRouter, Depends, File, Form, UploadFile

from app.core.auth import CurrentUser, current_user
from app.services.voice import orchestrator

router = APIRouter(prefix="/voice", tags=["voice"])


@router.post("/turn")
async def turn(audio: UploadFile = File(...), voice_session_id: str | None = Form(None), speak: bool = Form(True),
               u: CurrentUser = Depends(current_user)):
    data = await audio.read()
    ctype = (audio.content_type or "audio/webm").split(";")[0]
    import asyncio
    return await asyncio.to_thread(orchestrator.handle_turn, u.id, data, ctype, voice_session_id, speak)
