"""Pre-rendered acknowledgement clips (v3.1 §6.4; B0: realtime STT's end-of-turn silence eats most of the
1.2 s budget, so acks must not wait for live TTS).

Clips are rendered once per (model, speaker, language, phrase) with the same Bulbul voice the user hears,
kept in memory and on disk (BITEME_VOICE_ACK_DIR), and identified by a stable `clip_id`. The gateway plays a
clip only when the real reply has not started speaking within BITEME_VOICE_ACK_AFTER_MS; it never renders
an ack on the waiting path — a missing clip means a silent ack (the `ack` text still shows).

Phrases for hi/ta/kn/te are hand-written (native-speaker review pending); other languages are produced by
Sarvam Translate from English at warm-up time.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("biteme.voice")

ACK_TEXTS: dict[str, list[str]] = {
    "en-IN": ["Sure, one sec.", "On it."],
    "hi-IN": ["ठीक है, एक सेकंड।"],
    "ta-IN": ["சரி, ஒரு நொடி."],
    "kn-IN": ["ಸರಿ, ಒಂದು ಕ್ಷಣ."],
    "te-IN": ["సరే, ఒక్క క్షణం."],
}


def clip_id(model: str, speaker: str, language: str, text: str) -> str:
    return hashlib.sha1(f"{model}|{speaker}|{language}|{text}".encode()).hexdigest()[:16]


@dataclass
class Clip:
    clip_id: str
    language: str
    text: str
    audio: bytes
    fmt: str


class AckStore:
    def __init__(self, tts=None, translator=None, cache_dir: str | None = None, fmt: str | None = None):
        self.tts, self.translator = tts, translator
        self.dir = Path(cache_dir or os.environ.get("BITEME_VOICE_ACK_DIR") or ".voice_acks")
        self.fmt = fmt or os.environ.get("BITEME_TTS_CODEC", "wav")
        self.clips: dict[str, Clip] = {}
        self._warming: dict[tuple, asyncio.Task] = {}

    def texts(self, language: str) -> list[str]:
        if language in ACK_TEXTS:
            return ACK_TEXTS[language]
        if self.translator is not None:
            try:
                return [self.translator.translate(ACK_TEXTS["en-IN"][0], "en-IN", language)]
            except Exception as e:                            # noqa: BLE001
                log.info("ack translation for %s failed: %s", language, e)
        return []

    def planned(self, language: str, model: str, speaker: str) -> tuple[str, str] | None:
        """(clip_id, text) that the turn should announce — known before the audio exists."""
        texts = ACK_TEXTS.get(language) or []
        if not texts:
            return None
        t = texts[0]
        return clip_id(model, speaker, language, t), t

    def get(self, cid: str | None) -> Clip | None:
        if not cid:
            return None
        c = self.clips.get(cid)
        if c is None:
            for p in self.dir.glob(f"{cid}.*"):
                try:
                    lang, text = p.with_suffix(".txt").read_text(encoding="utf-8").split("\n", 1)
                    c = self.clips[cid] = Clip(cid, lang, text, p.read_bytes(), p.suffix[1:])
                except (OSError, ValueError):
                    continue
                break
        return c

    async def _render(self, language: str, model: str, speaker: str) -> int:
        n = 0
        for text in await asyncio.to_thread(self.texts, language):
            cid = clip_id(model, speaker, language, text)
            if self.get(cid) is not None:
                continue
            chunks = [c async for c in self.tts.stream(text, language=language, speaker=speaker, model=model)]
            audio = b"".join(chunks)
            if not audio:
                continue
            self.clips[cid] = Clip(cid, language, text, audio, self.fmt)
            try:
                self.dir.mkdir(parents=True, exist_ok=True)
                (self.dir / f"{cid}.{self.fmt}").write_bytes(audio)
                (self.dir / f"{cid}.txt").write_text(f"{language}\n{text}", encoding="utf-8")
            except OSError as e:
                log.info("ack clip not cached on disk: %s", e)
            n += 1
        return n

    def warm(self, language: str, model: str, speaker: str) -> asyncio.Task | None:
        """Start rendering (idempotent). Called when a voice session starts / changes language."""
        if self.tts is None:
            return None
        k = (language, model, speaker)
        t = self._warming.get(k)
        if t is None or (t.done() and t.exception() is not None):
            t = self._warming[k] = asyncio.ensure_future(self._render(language, model, speaker))
        return t
