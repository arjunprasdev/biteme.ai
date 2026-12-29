"""Voice fakes + WS client shared by tests (B7) and evals/voice.py: scripted STT / TTS / translator, a slow
streaming chat, and a WS voice client. Not used in production code."""
from __future__ import annotations

import asyncio
import collections
import json
import math
import struct
import threading
import time

from app.providers.sarvam_chat import ChatResult
from app.providers.sarvam_stt import STTEvent
from app.voice import lang as L


def loud_frame(ms: int = 100, rate: int = 16000, amp: int = 8000) -> bytes:
    n = rate * ms // 1000
    return struct.pack(f"<{n}h", *(int(amp * math.sin(2 * math.pi * 220 * i / rate)) for i in range(n)))


class FakeSTTSession:
    def __init__(self, provider):
        self.p, self.q = provider, asyncio.Queue()
        self.frames = 0
        self.partial_sent = False

    async def send_audio(self, pcm: bytes) -> None:
        self.frames += 1
        self.p.audio_bytes += len(pcm)
        if not self.partial_sent and self.p.script:
            self.partial_sent = True
            await self.q.put(STTEvent("partial", self.p.script[0][0][:6], self.p.script[0][1]))

    async def speech_end(self) -> None:
        if self.p.script:
            text, lang, conf = self.p.script.popleft()
            if self.p.final_delay_s:
                await asyncio.sleep(self.p.final_delay_s)
            self.partial_sent = False
            await self.q.put(STTEvent("final", text, lang, conf))

    async def events(self):
        while True:
            ev = await self.q.get()
            if ev is None:
                return
            yield ev

    async def close(self) -> None:
        await self.q.put(None)


class FakeSTT:
    def __init__(self, final_delay_s: float = 0.0):
        self.script: collections.deque = collections.deque()
        self.final_delay_s = final_delay_s
        self.opened = []
        self.audio_bytes = 0

    async def open(self, *, language="auto", sample_rate=16000):
        self.opened.append((language, sample_rate))
        return FakeSTTSession(self)


class FakeTTS:
    fmt = "wav"

    def __init__(self, chunk_delay_s: float = 0.0, chunks: int = 2):
        self.calls: list[dict] = []
        self.chunk_delay_s, self.chunks = chunk_delay_s, chunks
        self.lock = threading.Lock()

    async def stream(self, text, *, language, speaker, model):
        with self.lock:
            self.calls.append({"text": text, "language": language, "speaker": speaker, "model": model})
        for i in range(self.chunks):
            if self.chunk_delay_s:
                await asyncio.sleep(self.chunk_delay_s)
            yield b"RIFF" + f"{language}:{i}:".encode() + text.encode()[:16]


class FakeTranslator:
    """to English: looks up `glosses`; to other languages: '[xx-IN] text' (visible in assertions)."""

    def __init__(self, glosses: dict[str, str] | None = None):
        self.glosses = dict(glosses or {})
        self.calls: list[tuple] = []

    def translate(self, text, source, target):
        self.calls.append((text, source, target))
        if target.startswith("en"):
            return self.glosses.get(text.strip(), text)
        return f"[{target}] {text}"

    def identify(self, text):
        return L.by_script(text), None


class SlowChat:
    """Streams `n` deltas, `delay` s apart (for barge-in); honours on_delta exceptions like the real client."""

    def __init__(self, n=40, delay=0.05, word="protein "):
        self.n, self.delay, self.word = n, delay, word
        self.sent = 0
        self.calls = []

    def complete(self, *, model, messages, tools=None, on_delta=None, max_tokens=600, response_format=None,
                 temperature=None):
        self.calls.append(model)
        text = []
        for i in range(self.n):
            time.sleep(self.delay)
            d = (f"Sentence {i} is about {self.word.strip()}. ")
            if on_delta:
                on_delta(d)
            self.sent += 1
            text.append(d)
        return ChatResult("".join(text), [], {}, model, 1.0, 1.0, "stop")


class VoiceClient:
    """Wraps a TestClient websocket. Every server message is collected (bytes as {'bytes': n, 'head': …})."""

    def __init__(self, ws, stt: FakeSTT | None):
        self.ws, self.stt = ws, stt
        self.log: list[dict] = []

    def recv(self) -> dict:
        m = self.ws.receive()
        if m.get("type") == "websocket.close":
            raise ConnectionError(f"closed {m.get('code')}")
        if m.get("bytes") is not None:
            d = {"bytes": len(m["bytes"]), "head": m["bytes"][:24]}
        else:
            d = json.loads(m["text"])
        self.log.append(d)
        return d

    def until(self, pred, limit=2000) -> list[dict]:
        out = []
        for _ in range(limit):
            d = self.recv()
            out.append(d)
            if pred(d):
                return out
        raise AssertionError("predicate not met")

    def start(self, **kw) -> dict:
        self.ws.send_json({"type": "start", **kw})
        return self.until(lambda d: d.get("type") == "voice.ready")[-1]

    def say(self, text, lang="en-IN", conf=None, frames=3) -> list[dict]:
        self.stt.script.append((text, lang, conf))
        for _ in range(frames):
            self.ws.send_bytes(loud_frame())
        self.ws.send_json({"type": "end_of_speech"})
        return self.turn()

    def type(self, text, language=None) -> list[dict]:
        m = {"type": "text", "text": text}
        if language:
            m["language"] = language
        self.ws.send_json(m)
        return self.turn()

    def turn(self) -> list[dict]:
        return self.until(lambda d: d.get("type") == "voice.trace")


def of(msgs, typ):
    return [m for m in msgs if m.get("type") == typ]


def cards(msgs, kind=None):
    out = [m["data"]["card"] for m in of(msgs, "card")]
    return [c for c in out if kind is None or c.get("card") == kind]


def spoken(msgs):
    return " ".join(m["data"]["text"] for m in of(msgs, "tts.start") if m["data"].get("kind") != "ack")


def trace(msgs):
    return of(msgs, "voice.trace")[-1]["data"]
