"""Single source of truth for which language works with which Sarvam product.

Verified from docs (Dec 2026):
- Saaras v4 STT: 22 Indian languages + English (auto-detect).
- Bulbul (v3 and v4-flash): 11 languages. v4-flash personas exist for
  hi, en, bn, gu, kn, mr, pa, ta, te -- NOT ml / od (use bulbul:v3 there).
- Mayura: 11 languages (10 Indian + English), source 'auto' supported.
- sarvam-translate:v1: 22 + English, explicit source, formal only.
- Prism: English + 10 Indian languages + Hinglish.
Odia is 'od-IN' for Mayura/Bulbul.
"""

BULBUL_LANGS = {"hi-IN", "bn-IN", "ta-IN", "te-IN", "gu-IN", "kn-IN",
                "ml-IN", "mr-IN", "pa-IN", "od-IN", "en-IN"}
MAYURA_LANGS = set(BULBUL_LANGS)
V4_PERSONA_LANGS = BULBUL_LANGS - {"ml-IN", "od-IN"}

# v4-flash persona per language. Only en/hi are confirmed IDs from the docs.
# TODO (Day 1): open the voice catalog (docs -> Text to Speech -> Voices) and fill the rest.
# A missing entry automatically falls back to bulbul:v3 + TTS_FALLBACK_SPEAKER.
V4_VOICES: dict[str, str | None] = {
    "en-IN": "simran_en_customer",
    "hi-IN": "aparna_hi_customer",
    "ta-IN": None, "te-IN": None, "kn-IN": None, "bn-IN": None,
    "gu-IN": None, "mr-IN": None, "pa-IN": None,
}
HINGLISH_VOICE = "simran_enhi_customer"

LANGUAGE_NAMES = {
    "hi-IN": "Hindi", "bn-IN": "Bengali", "ta-IN": "Tamil", "te-IN": "Telugu",
    "gu-IN": "Gujarati", "kn-IN": "Kannada", "ml-IN": "Malayalam", "mr-IN": "Marathi",
    "pa-IN": "Punjabi", "od-IN": "Odia", "en-IN": "English",
}


def normalize(code: str | None) -> str | None:
    if not code:
        return None
    code = code.strip()
    if code in ("or-IN", "or"):
        return "od-IN"
    if "-" not in code:
        code = f"{code}-IN"
    return code


def can_speak(code: str | None) -> bool:
    return normalize(code) in BULBUL_LANGS


def speech_language(code: str | None, fallback: str = "en-IN") -> str:
    """Language Bulbul should speak in; falls back when the user's language has no TTS."""
    code = normalize(code)
    return code if code in BULBUL_LANGS else fallback


def name(code: str | None) -> str:
    return LANGUAGE_NAMES.get(normalize(code) or "", code or "unknown")
