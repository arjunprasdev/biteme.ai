from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, Field

from app.api.deps import UserId, repos_dep, sarvam_dep, sarvam_optional
from app.core.errors import AppError
from app.services.voice.orchestrator import handle_text, voice_turn

router = APIRouter(prefix="/voice", tags=["voice"])


@router.post("/turn")
async def turn(audio: UploadFile = File(...), language: str | None = Form(default=None),
               want_audio: bool = Form(default=True), user_id: str = UserId, repos=Depends(repos_dep),
               sarvam=Depends(sarvam_dep)):
    data = await audio.read()
    if len(data) < 800:
        raise AppError("Recording too short", code="too_short")
    if len(data) > 4 * 1024 * 1024:
        raise AppError("Recording too long — keep it under 30 seconds", code="too_long")
    return await voice_turn(repos, sarvam, user_id, audio=data, mime=audio.content_type or "audio/webm",
                            language_hint=language if language and language != "auto" else None, want_audio=want_audio)


class TextTurn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


@router.post("/text")
async def text_turn(body: TextTurn, user_id: str = UserId, repos=Depends(repos_dep), sarvam=Depends(sarvam_optional)):
    """Typed fallback for the voice agent (same handlers, no STT/TTS)."""
    res = await handle_text(repos, sarvam, user_id, body.text)
    return {"transcript": body.text, "language": "en-IN", "intent": res["intent"], "reply_text": res["reply_en"],
            "card": res["card"], "audio_b64": None}
