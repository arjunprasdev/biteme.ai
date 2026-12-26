"""Saaras v4 speech-to-text (REST: clips <= 30 s, webm/wav/mp3/ogg accepted)."""
from dataclasses import dataclass

from app.core.config import get_settings
from app.core.errors import ProviderError, ValidationProblem
from app.core.tracing import traced
from app.providers.client import get_client
from app.providers.languages import normalize


@dataclass
class Transcript:
    text: str
    language_code: str | None


@traced("stt")
def transcribe(audio: bytes, *, filename="audio.webm", content_type="audio/webm",
               mode="transcribe", language_code: str | None = None,
               keyterms: list[str] | None = None) -> Transcript:
    if not audio:
        raise ValidationProblem("empty audio")
    s = get_settings()
    kw: dict = {"file": (filename, audio, content_type), "model": s.stt_model, "mode": mode}
    if language_code:
        kw["language_code"] = normalize(language_code)
    if keyterms and s.stt_model.startswith("saaras:v4"):
        kw["keyterms"] = [k[:64] for k in dict.fromkeys(keyterms) if k][:50]
    try:
        r = get_client().speech_to_text.transcribe(**kw)
    except Exception as e:  # noqa: BLE001
        raise ProviderError("stt", str(e)) from e
    return Transcript((getattr(r, "transcript", "") or "").strip(), normalize(getattr(r, "language_code", None)))
