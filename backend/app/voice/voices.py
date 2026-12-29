"""Which Bulbul voice speaks a reply (B7).

Facts from Sarvam's docs (checked during B7, not live-tested):
* bulbul:v4-flash persona IDs look like `name_lang_style`, but the language tag is NOT a restriction —
  any supported language_code works with any persona.
* Since the 23 Dec 2026 changelog v4-flash has dedicated Malayalam and Odia voices
  (e.g. `sreejith_ml_customer`, `ipsita_or_customer`), so B0's "ml/od need bulbul:v3" no longer holds.

Choice order for a reply language L:
  1. the profile voice_id, if its language tag matches L (the user's own pick, native voice);
  2. a configured native persona for L (BUILTIN + BITEME_TTS_SPEAKERS='{"ta-IN": "<persona>"}');
  3. the profile voice_id anyway (any persona can speak any language);
  4. DEFAULT (simran_en_customer, verified live in B0).
Every supported language is therefore spoken. Tamil/Kannada/Telugu native persona IDs were not in the docs
we could read, so they are NOT built in — pick them from the Voices page and set BITEME_TTS_SPEAKERS.
"""
from __future__ import annotations

import json
import os

MODEL = "bulbul:v4-flash"
DEFAULT = "simran_en_customer"
BUILTIN = {"en-IN": "simran_en_customer", "hi-IN": "aparna_hi_customer",          # B0 s04 (live)
           "ml-IN": "sreejith_ml_customer", "od-IN": "ipsita_or_customer"}        # docs changelog (not live)
_TAG = {"od-IN": "or"}                                                            # Odia IDs use `or`


def _configured() -> dict[str, str]:
    try:
        extra = json.loads(os.environ.get("BITEME_TTS_SPEAKERS") or "{}")
    except json.JSONDecodeError:
        extra = {}
    return {**BUILTIN, **{k: v for k, v in extra.items() if isinstance(v, str) and v}}


def _tag(voice_id: str) -> str | None:
    parts = voice_id.split("_")
    return parts[1] if len(parts) >= 3 else None


def speaker_for(language: str, voice_id: str | None = None) -> tuple[str, str]:
    """(model, speaker) for a reply in `language`. Never None: every language is spoken."""
    want = _TAG.get(language, language.split("-")[0])
    if voice_id and _tag(voice_id) == want:
        return MODEL, voice_id
    native = _configured().get(language)
    if native:
        return MODEL, native
    return MODEL, voice_id or DEFAULT
