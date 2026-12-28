from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, Field

from app.api.deps import UserId, repos_dep, sarvam_dep, sarvam_optional
from app.core.errors import AppError
from app.services.voice.orchestrator import conversation_turn, voice_turn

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
    language: str | None = None
    text: str = Field(min_length=1, max_length=500)


@router.post("/text")
async def text_turn(body: TextTurn, user_id: str = UserId, repos=Depends(repos_dep), sarvam=Depends(sarvam_optional)):
    """Detect the typed language independently of the requested reply language. No TTS."""
    if sarvam is None and any(c.isalpha() and not c.isascii() for c in body.text):
        raise AppError("Language detection is unavailable. Please try again.", status=503)
    detected = await sarvam.detect_language(body.text) if sarvam else "en-IN"
    return await conversation_turn(repos, sarvam, user_id, body.text, input_language=detected,
                                   output_language=body.language, want_audio=False)
