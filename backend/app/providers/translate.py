"""Mayura (11 langs, colloquial, auto-detect, romanize) / sarvam-translate (22 langs)."""
from app.core.config import get_settings
from app.core.errors import ProviderError
from app.core.tracing import traced
from app.providers.client import get_client
from app.providers.languages import MAYURA_LANGS, normalize


@traced("translate")
def translate(text: str, target: str, *, source: str = "auto", mode: str = "modern-colloquial",
              output_script: str | None = None) -> str:
    s = get_settings()
    target = normalize(target)
    src = "auto" if source == "auto" else normalize(source)
    if not text.strip() or src == target and not output_script:
        return text
    use_mayura = target in MAYURA_LANGS and (src == "auto" or src in MAYURA_LANGS)
    kw: dict = {"input": text[: 1000 if use_mayura else 2000], "source_language_code": src,
                "target_language_code": target}
    if use_mayura:
        kw.update(model=s.translate_model, mode=mode)
        if output_script:
            kw["output_script"] = output_script
    else:
        if src == "auto":
            raise ProviderError("translate", "sarvam-translate needs an explicit source language")
        kw.update(model=s.translate_model_wide, mode="formal")
    try:
        return get_client().text.translate(**kw).translated_text
    except Exception as e:  # noqa: BLE001
        raise ProviderError("translate", str(e)) from e
