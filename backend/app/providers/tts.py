"""Bulbul TTS with persona routing, beta toggle and automatic v3 fallback."""
import base64
from dataclasses import dataclass

from app.core.config import get_settings
from app.core.errors import ProviderError, ValidationProblem
from app.core.tracing import traced
from app.providers.client import get_client
from app.providers.languages import V4_VOICES, normalize, speech_language


@dataclass
class Speech:
    audio: bytes
    model: str
    speaker: str
    language_code: str

    @property
    def b64(self) -> str:
        return base64.b64encode(self.audio).decode()


def _voice(lang: str, speaker: str | None) -> tuple[str, str | None]:
    s = get_settings()
    if s.use_beta_tts and s.tts_beta_model:
        return s.tts_beta_model, speaker
    persona = speaker or V4_VOICES.get(lang)
    if persona and s.tts_model.startswith("bulbul:v4"):
        return s.tts_model, persona
    return s.tts_fallback_model, s.tts_fallback_speaker


def _call(model, speaker, text, lang, pace):
    c = get_client()
    kw = {"text": text, "model": model, "pace": pace}
    if speaker:
        kw["speaker"] = speaker
    try:
        return c.text_to_speech.convert(language_code=lang, **kw)
    except TypeError:  # older SDK parameter name
        return c.text_to_speech.convert(target_language_code=lang, **kw)


@traced("tts")
def synthesize(text: str, language_code: str, *, speaker: str | None = None, pace: float = 1.0) -> Speech:
    text = (text or "").strip()[: get_settings().tts_max_chars]
    if not text:
        raise ValidationProblem("empty text")
    s = get_settings()
    lang = speech_language(normalize(language_code))
    model, spk = _voice(lang, speaker)
    try:
        r = _call(model, spk, text, lang, min(max(pace, 0.5), 2.0))
    except Exception as first:  # noqa: BLE001
        if (model, spk) == (s.tts_fallback_model, s.tts_fallback_speaker):
            raise ProviderError("tts", str(first)) from first
        model, spk = s.tts_fallback_model, s.tts_fallback_speaker
        try:
            r = _call(model, spk, text, lang, pace)
        except Exception as e:  # noqa: BLE001
            raise ProviderError("tts", f"{first} | fallback: {e}") from e
    audios = getattr(r, "audios", None) or []
    if not audios:
        raise ProviderError("tts", "no audio returned")
    return Speech(b"".join(base64.b64decode(a) for a in audios), model, spk or "default", lang)
