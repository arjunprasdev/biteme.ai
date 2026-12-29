"""Voice Lounge routes (B7).

  WS  /api/voice/stream            full-duplex voice (protocol: app/voice/session.py)
  GET /api/voice/acks/{clip_id}    a pre-rendered ack clip (the client may cache clips and play them locally)

WebSocket auth: browsers cannot set headers on a WebSocket, so the token comes as `?access_token=<jwt>` and is
verified by `services["ws_auth"](token) -> UUID | None`. MERGE (required): set ws_auth to v1's Supabase JWT
verification. B9: rate limits — connect (bucket voice_session) closes with 4429; each utterance (voice_turn)
answers `voice.error {code: rate_limited}`. With BITEME_ENV=test only, `X-Debug-User-Id` (header) or `?debug_user_id=` is accepted, like
the REST routes. Close codes: 4401 not authenticated, 4429 rate limited, 4503 runtime missing.
"""
from __future__ import annotations

import asyncio
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, WebSocket
from fastapi.responses import Response

from app.api.v3.deps import current_user_id, runtime
from app.core import obs, ratelimit, usage
from app.core.settings_v3 import get_settings
from app.voice.session import VoiceSession

router = APIRouter(tags=["voice"])
log = logging.getLogger("biteme.voice")
MEDIA = {"wav": "audio/wav", "mp3": "audio/mpeg", "linear16": "audio/L16", "pcm": "audio/L16", "opus": "audio/ogg"}


def ws_user(ws: WebSocket, rt) -> UUID | None:
    token = ws.query_params.get("access_token")
    verify = rt.services.get("ws_auth")
    if token and verify is not None:
        try:
            return verify(token)
        except Exception:                                   # noqa: BLE001
            return None
    if get_settings().env == "test":
        raw = ws.headers.get("x-debug-user-id") or ws.query_params.get("debug_user_id")
        try:
            return UUID(raw) if raw else None
        except ValueError:
            return None
    return None


@router.websocket("/api/voice/stream")
async def voice_stream(ws: WebSocket):
    rt = getattr(ws.app.state, "v3", None)
    if rt is None:
        await ws.close(code=4503)
        return
    user = ws_user(ws, rt)
    if user is None:
        await ws.close(code=4401)
        return
    rl = await asyncio.to_thread(ratelimit.check_decision, rt, user, "voice_session")      # B9
    if not rl.allowed:
        await ws.close(code=4429, reason=f"rate_limited; retry after {rl.retry_after_s}s")
        return
    await ws.accept()
    sess = VoiceSession(ws, rt, user, settings=rt.services.get("voice_settings"))
    try:
        with obs.scope(voice_session=sess.id), usage.as_user(user):
            await sess.run()
    finally:
        log.info("voice session %s closed after %d turns", sess.id, sess.turn_no)


@router.get("/api/voice/acks/{clip_id}")
def ack_clip(clip_id: str, user=Depends(current_user_id), rt=Depends(runtime)):
    store = rt.services.get("ack_store")
    clip = store.get(clip_id) if store is not None and clip_id.isalnum() else None
    if clip is None:
        raise HTTPException(404, "clip not found")
    return Response(clip.audio, media_type=MEDIA.get(clip.fmt, "application/octet-stream"),
                    headers={"Cache-Control": "public, max-age=604800, immutable", "X-Clip-Text": clip.text.encode().hex()})
