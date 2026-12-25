"""Bulbul text-to-speech with automatic voice/model routing and beta toggle."""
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
    mime: str
    model: str
    speaker: str
    language_code: str


def resolve_voice(language_code: str, speaker: str | None = None,
                  use_beta: bool | None = None) -> tuple[str, str | None]:
    s = get_settings()
    beta = s.use_beta_tts if use_beta is None else use_beta
    if beta and s.tts_beta_model:
        # Beta speaker IDs unknown until the email is checked; pass explicitly or omit.
        return s.tts_beta_model, speaker
    persona = speaker or V4_VOICES.get(language_code)
    if persona and s.tts_model.startswith("bulbul:v4"):
        return s.tts_model, persona
    return s.tts_fallback_model, s.tts_fallback_speaker


def _call(model: str, speaker: str | None, text: str, lang: str, pace: float):
    client = get_client()
    kwargs = {"text": text, "model": model, "pace": pace}
    if speaker:
        kwargs["speaker"] = speaker
    try:
        return client.text_to_speech.convert(language_code=lang, **kwargs)
    except TypeError:
        # Older SDKs named it target_language_code.
        return client.text_to_speech.convert(target_language_code=lang, **kwargs)


@traced("tts")
def synthesize(text: str, language_code: str, *, speaker: str | None = None,
               pace: float = 1.0, use_beta: bool | None = None) -> Speech:
    text = (text or "").strip()
    if not text:
        raise ValidationProblem("empty text")
    s = get_settings()
    text = text[: s.tts_max_chars]
    lang = speech_language(normalize(language_code))
    pace = min(max(pace, 0.5), 2.0)

    model, spk = resolve_voice(lang, speaker, use_beta)
    try:
        resp = _call(model, spk, text, lang, pace)
    except Exception as first:  # noqa: BLE001
        # Safety net: beta or persona problems -> retry on the stable fallback voice.
        if (model, spk) == (s.tts_fallback_model, s.tts_fallback_speaker):
            raise ProviderError("tts", str(first)) from first
        model, spk = s.tts_fallback_model, s.tts_fallback_speaker
        try:
            resp = _call(model, spk, text, lang, pace)
        except Exception as e:  # noqa: BLE001
            raise ProviderError("tts", f"{first} | fallback: {e}") from e

    audios = getattr(resp, "audios", None) or []
    if not audios:
        raise ProviderError("tts", "no audio returned")
    audio = b"".join(base64.b64decode(a) for a in audios)
    return Speech(audio=audio, mime="audio/wav", model=model, speaker=spk or "default",
                  language_code=lang)
