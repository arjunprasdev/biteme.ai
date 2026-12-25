"""Text translation: Mayura for the 11 core languages, sarvam-translate for the rest."""
import re
from dataclasses import dataclass

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.core.tracing import traced
from app.providers.client import get_client
from app.providers.languages import MAYURA_LANGS, normalize

MAYURA_MAX, WIDE_MAX = 1000, 2000


@dataclass
class Translation:
    text: str
    source_language_code: str | None
    target_language_code: str
    model: str


def _chunks(text: str, limit: int) -> list[str]:
    parts, cur = [], ""
    for sent in re.split(r"(?<=[.!?।])\s+", text):
        if len(cur) + len(sent) + 1 > limit and cur:
            parts.append(cur)
            cur = ""
        cur = f"{cur} {sent}".strip()
    if cur:
        parts.append(cur)
    return [p[:limit] for p in parts]


@traced("translate")
def translate(text: str, target: str, *, source: str = "auto",
              mode: str = "modern-colloquial", speaker_gender: str | None = None) -> Translation:
    s = get_settings()
    target = normalize(target)
    src = "auto" if source == "auto" else normalize(source)
    if src == target or not text.strip():
        return Translation(text, src, target, "none")

    use_mayura = target in MAYURA_LANGS and (src == "auto" or src in MAYURA_LANGS)
    if use_mayura:
        model, limit, kw = s.translate_model, MAYURA_MAX, {"mode": mode}
    else:
        if src == "auto":
            raise ProviderError("translate", "sarvam-translate needs an explicit source language")
        model, limit, kw = s.translate_model_wide, WIDE_MAX, {"mode": "formal"}
    if speaker_gender:
        kw["speaker_gender"] = speaker_gender

    out, detected = [], None
    try:
        for chunk in _chunks(text, limit):
            r = get_client().text.translate(input=chunk, source_language_code=src,
                                            target_language_code=target, model=model, **kw)
            out.append(r.translated_text)
            detected = detected or getattr(r, "source_language_code", None)
    except Exception as e:  # noqa: BLE001
        raise ProviderError("translate", str(e)) from e
    return Translation(" ".join(out), normalize(detected) or src, target, model)
