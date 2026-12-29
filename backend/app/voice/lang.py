"""Language handling for voice turns (B7).

Reply language precedence: STT-detected language of THIS utterance (Saaras `language_code=auto`) → Sarvam
LID for typed/injected text → Unicode script of the text → the session language → profile preferred_language.
Romanised Hindi ("mujhe kya khana chahiye") is Latin script: only LID can tell it apart from English.
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger("biteme.voice")

SUPPORTED = ("en-IN", "hi-IN", "bn-IN", "gu-IN", "kn-IN", "ml-IN", "mr-IN", "od-IN", "pa-IN", "ta-IN", "te-IN")
_SCRIPTS = [  # (regex of the block, language) — Devanagari is assumed Hindi (Marathi needs LID)
    (re.compile(r"[\u0900-\u097F]"), "hi-IN"), (re.compile(r"[\u0B80-\u0BFF]"), "ta-IN"),
    (re.compile(r"[\u0C80-\u0CFF]"), "kn-IN"), (re.compile(r"[\u0C00-\u0C7F]"), "te-IN"),
    (re.compile(r"[\u0D00-\u0D7F]"), "ml-IN"), (re.compile(r"[\u0980-\u09FF]"), "bn-IN"),
    (re.compile(r"[\u0A80-\u0AFF]"), "gu-IN"), (re.compile(r"[\u0A00-\u0A7F]"), "pa-IN"),
    (re.compile(r"[\u0B00-\u0B7F]"), "od-IN"),
]


def normalize(code: str | None) -> str | None:
    """'hi' / 'hi-in' / 'HI-IN' → 'hi-IN'; unknown → None. 'auto'/'unknown' → None."""
    if not code:
        return None
    c = code.strip().replace("_", "-")
    if c.lower() in ("auto", "unknown", ""):
        return None
    base = c.split("-")[0].lower()
    base = {"or": "od"}.get(base, base)
    cand = f"{base}-IN"
    return cand if cand in SUPPORTED else None


def by_script(text: str) -> str | None:
    counts = {}
    for rx, lang in _SCRIPTS:
        n = len(rx.findall(text or ""))
        if n:
            counts[lang] = counts.get(lang, 0) + n
    if counts:
        return max(counts, key=counts.get)
    return "en-IN" if re.search(r"[A-Za-z]", text or "") else None


def detect(text: str, *, stt_language: str | None = None, translator=None,
           fallback: str = "en-IN") -> tuple[str, str]:
    """Returns (language, source) where source ∈ stt | lid | script | session."""
    if (l := normalize(stt_language)):
        return l, "stt"
    script = by_script(text)
    if translator is not None and (script in (None, "en-IN") or script == "hi-IN"):
        try:                                          # Latin may be romanised Indic; Devanagari may be Marathi
            l, _ = translator.identify(text)
            if (l := normalize(l)):
                return l, "lid"
        except Exception as e:                        # noqa: BLE001 — detection is best-effort
            log.info("LID failed, using script: %s", e)
    if script:
        return script, "script"
    return normalize(fallback) or "en-IN", "session"
