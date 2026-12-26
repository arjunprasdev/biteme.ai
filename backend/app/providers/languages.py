"""Which language works with which Sarvam product (verified against docs, Dec 2026).
Saaras v4: 22 Indian + English. Bulbul: 11 (v4-flash personas: hi en bn gu kn mr pa ta te).
Mayura: 11 incl. auto-detect. Prism: English + 10 Indian + Hinglish. Odia = od-IN."""
BULBUL_LANGS = {"hi-IN", "bn-IN", "ta-IN", "te-IN", "gu-IN", "kn-IN", "ml-IN", "mr-IN", "pa-IN", "od-IN", "en-IN"}
MAYURA_LANGS = set(BULBUL_LANGS)

# Confirmed v4-flash persona IDs from the docs. Fill the rest from the voice catalog;
# missing entries automatically fall back to bulbul:v3.
V4_VOICES: dict[str, str | None] = {
    "en-IN": "simran_en_customer", "hi-IN": "aparna_hi_customer",
    "ta-IN": None, "te-IN": None, "kn-IN": None, "bn-IN": None, "gu-IN": None, "mr-IN": None, "pa-IN": None,
}
LANGUAGE_NAMES = {"hi-IN": "Hindi", "bn-IN": "Bengali", "ta-IN": "Tamil", "te-IN": "Telugu", "gu-IN": "Gujarati",
                  "kn-IN": "Kannada", "ml-IN": "Malayalam", "mr-IN": "Marathi", "pa-IN": "Punjabi",
                  "od-IN": "Odia", "en-IN": "English"}


def normalize(code: str | None) -> str | None:
    if not code:
        return None
    code = code.strip()
    if code in ("or-IN", "or"):
        return "od-IN"
    return code if "-" in code else f"{code}-IN"


def speech_language(code: str | None, fallback: str = "en-IN") -> str:
    c = normalize(code)
    return c if c in BULBUL_LANGS else fallback


def docai_language(code: str | None) -> str:
    c = normalize(code) or "en-IN"
    return "or-IN" if c == "od-IN" else c


def name(code: str | None) -> str:
    return LANGUAGE_NAMES.get(normalize(code) or "", code or "English")
