import re
import unicodedata

_PRICE = re.compile(r"(₹|rs\.?|inr)?\s*\d+([.,/]\d+)*\s*(/-)?", re.I)
_NOISE = re.compile(r"[\*\|•·…_~#@\(\)\[\]{}:;!?\"'`.,]+")
_QTY = re.compile(r"\b(\d+\s*)?(pcs?|pieces?|nos|plate|half|full|qtr|quarter)\b", re.I)


def norm(text: str) -> str:
    """Lowercase, strip prices/punctuation, collapse spaces. Keeps any script (Tamil, Devanagari...)."""
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = _PRICE.sub(" ", t)
    t = _QTY.sub(" ", t)
    t = _NOISE.sub(" ", t)
    t = t.replace("-", " ").replace("/", " ")
    return re.sub(r"\s+", " ", t).strip()


def is_latin(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return not letters or sum(c.isascii() for c in letters) / len(letters) > 0.8
