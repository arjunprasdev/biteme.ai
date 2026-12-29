"""Bulbul streaming TTS (B7) — `wss /text-to-speech/ws?model=<model>&send_completion_event=true`.

Protocol as used by B0 spike s04 (docs …/text-to-speech/streaming-api/web-socket):
  → {"type":"config","data":{"language_code","speaker","output_audio_codec"}} → {"type":"text","data":{"text"}}
  → {"type":"flush"};  ← {"type":"audio","data":{"audio": b64}}… ← {"type":"event","data":{"event_type":"final"}}
Idle connections close after 60 s (B0). One connection per utterance keeps barge-in trivial (closing the
socket stops generation) at the cost of a connect per sentence; a pooled/persistent socket is an optimisation
once s04 measures connect time. Codec: BITEME_TTS_CODEC (default wav — each chunk may carry its own RIFF
header, which browsers can decode chunk by chunk). First-audio latency is NOT measured yet (s04 pending).
"""
from __future__ import annotations

import base64
import json
import os
from typing import AsyncIterator, Protocol

from app.providers.resilience import ProviderError, async_guard
from app.providers.sarvam_stt import _ws_connect


class TTSProvider(Protocol):
    fmt: str

    def stream(self, text: str, *, language: str, speaker: str, model: str) -> AsyncIterator[bytes]: ...


class SarvamStreamingTTS:
    def __init__(self, api_key: str | None = None, ws_base: str | None = None, codec: str | None = None):
        self.key = api_key or os.environ["SARVAM_API_KEY"]
        self.base = (ws_base or os.environ.get("SARVAM_WS_BASE", "wss://api.sarvam.ai")).rstrip("/")
        self.fmt = codec or os.environ.get("BITEME_TTS_CODEC", "wav")

    async def stream(self, text: str, *, language: str, speaker: str, model: str) -> AsyncIterator[bytes]:
        url = f"{self.base}/text-to-speech/ws?model={model}&send_completion_event=true"
        async with async_guard("sarvam_tts"), _ws_connect(url, {"Api-Subscription-Key": self.key}) as ws:
            await ws.send(json.dumps({"type": "config", "data": {"language_code": language, "speaker": speaker,
                                                                  "output_audio_codec": self.fmt}}))
            await ws.send(json.dumps({"type": "text", "data": {"text": text[:2500]}}))
            await ws.send(json.dumps({"type": "flush"}))
            async for raw in ws:
                msg = json.loads(raw)
                typ = msg.get("type")
                if typ == "audio":
                    yield base64.b64decode((msg.get("data") or {}).get("audio") or "")
                elif typ == "event" and (msg.get("data") or {}).get("event_type") == "final":
                    return
                elif typ == "error":
                    raise ProviderError("sarvam_tts", f"tts error: {str(msg)[:300]}")


def default_tts() -> SarvamStreamingTTS | None:
    return SarvamStreamingTTS() if os.environ.get("SARVAM_API_KEY") else None
