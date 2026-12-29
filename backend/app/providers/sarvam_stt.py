"""Saaras v4 realtime streaming STT (B7) — `wss /speech-to-text-realtime/ws`.

Documented (docs.sarvam.ai …/speech-to-text/realtime-streaming, read in B0/B7):
  query: language_code (BCP-47 | auto), model=saaras:v4, mode=transcribe, endpointing=vad|manual,
         encoding=linear16, sample_rate=8000|16000 (others close with 4000), silence_duration_ms (default 1000),
         threshold, min_speech_duration_ms, prefix_padding_ms; header api-subscription-key
  audio:  {"event": "audio_input", "audio": "<base64 linear16 mono>"}
  server: transcript.partial / transcript.final (detected language on each), structured error events
          {code, is_fatal, message}; manual turn control via client speech_start / speech_end / flush.
NOT verified (spike s05 has not run with a key): the exact JSON field names inside partial/final events and
the exact shape of the client speech_end / flush messages. `normalize_event` therefore accepts several
shapes, and the manual-endpointing messages are isolated in `RealtimeSTTSession.speech_end`. Bind to the raw
messages recorded by s05 before production.

Endpointing: default `vad` with silence_duration_ms=BITEME_STT_SILENCE_MS (600; B0 decision: the 1,000 ms
default eats most of the 1.2 s budget). A client `end_of_speech` additionally asks for an immediate final.
"""
from __future__ import annotations

import asyncio
import base64
import inspect
import json
import logging
import os
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Protocol

log = logging.getLogger("biteme.voice")


@dataclass
class STTEvent:
    kind: str                       # partial | final | speech_start | speech_end | error | other
    text: str = ""
    language: str | None = None
    confidence: float | None = None
    fatal: bool = False
    raw: dict = field(default_factory=dict)


def _first(d: dict, *keys):
    for k in keys:
        v = d.get(k)
        if v not in (None, ""):
            return v
    return None


def normalize_event(msg: dict) -> STTEvent:
    typ = str(msg.get("type") or msg.get("event") or "").lower()
    data = msg.get("data") if isinstance(msg.get("data"), dict) else msg
    text = _first(data, "transcript", "text") or ""
    lang = _first(data, "language_code", "language", "detected_language")
    conf = _first(data, "confidence")                 # transcript confidence, when the server sends one
    if typ.endswith("partial") or "partial" in typ or data.get("is_final") is False:
        kind = "partial"
    elif "final" in typ or data.get("is_final") is True or typ == "data" and text:
        kind = "final"
    elif "error" in typ:
        return STTEvent("error", str(_first(data, "message", "error") or msg), fatal=bool(data.get("is_fatal")),
                        raw=msg)
    elif "speech_start" in typ or "start_speech" in typ:
        kind = "speech_start"
    elif "speech_end" in typ or "end_speech" in typ:
        kind = "speech_end"
    else:
        kind = "other"
    try:
        conf = float(conf) if conf is not None else None
    except (TypeError, ValueError):
        conf = None
    return STTEvent(kind, str(text).strip(), lang, conf, raw=msg)


class STTSession(Protocol):
    async def send_audio(self, pcm: bytes) -> None: ...
    async def speech_end(self) -> None: ...
    def events(self) -> AsyncIterator[STTEvent]: ...
    async def close(self) -> None: ...


class STTProvider(Protocol):
    async def open(self, *, language: str = "auto", sample_rate: int = 16000) -> STTSession: ...


def _ws_connect(url: str, headers: dict[str, str]):
    import websockets
    params = inspect.signature(websockets.connect.__init__).parameters
    key = "additional_headers" if "additional_headers" in params else "extra_headers"
    return websockets.connect(url, **{key: headers}, max_size=None, open_timeout=5)


class RealtimeSTTSession:
    def __init__(self, ws):
        self.ws = ws

    async def send_audio(self, pcm: bytes) -> None:
        await self.ws.send(json.dumps({"event": "audio_input", "audio": base64.b64encode(pcm).decode()}))

    async def speech_end(self) -> None:
        # UNVERIFIED shape (see module doc); harmless if the server ignores it in vad mode.
        await self.ws.send(json.dumps({"event": "flush"}))

    async def events(self) -> AsyncIterator[STTEvent]:
        async for raw in self.ws:
            if isinstance(raw, bytes):
                continue
            try:
                yield normalize_event(json.loads(raw))
            except (ValueError, TypeError):
                continue

    async def close(self) -> None:
        try:
            await self.ws.close()
        except Exception:                                   # noqa: BLE001
            pass


class SarvamRealtimeSTT:
    def __init__(self, api_key: str | None = None, ws_base: str | None = None, silence_ms: int | None = None,
                 endpointing: str | None = None):
        self.key = api_key or os.environ["SARVAM_API_KEY"]
        self.base = (ws_base or os.environ.get("SARVAM_WS_BASE", "wss://api.sarvam.ai")).rstrip("/")
        self.silence_ms = int(silence_ms or os.environ.get("BITEME_STT_SILENCE_MS", "600"))
        self.endpointing = endpointing or os.environ.get("BITEME_STT_ENDPOINTING", "vad")

    def url(self, language: str, sample_rate: int) -> str:
        q: dict[str, Any] = {"language_code": language or "auto", "model": "saaras:v4", "mode": "transcribe",
                             "encoding": "linear16", "sample_rate": sample_rate, "endpointing": self.endpointing}
        if self.endpointing == "vad":
            q["silence_duration_ms"] = self.silence_ms
        return f"{self.base}/speech-to-text-realtime/ws?{urllib.parse.urlencode(q)}"

    async def open(self, *, language: str = "auto", sample_rate: int = 16000) -> RealtimeSTTSession:
        if sample_rate not in (8000, 16000):
            raise ValueError("Saaras realtime accepts 8000 or 16000 Hz only")
        from app.providers.resilience import async_guard
        async with async_guard("sarvam_stt"):          # B9: breaker on connect (open → fail fast, voice.error)
            ws = await _ws_connect(self.url(language, sample_rate), {"api-subscription-key": self.key})
        return RealtimeSTTSession(ws)


def default_stt() -> SarvamRealtimeSTT | None:
    return SarvamRealtimeSTT() if os.environ.get("SARVAM_API_KEY") else None
