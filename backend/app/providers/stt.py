"""Saaras v4 speech-to-text (REST, clips <= 30 s; accepts webm/wav/mp3/ogg...)."""
from dataclasses import dataclass

from app.core.config import get_settings
from app.core.errors import ProviderError, ValidationProblem
from app.core.tracing import traced
from app.providers.client import get_client
from app.providers.languages import normalize

MODES = {"transcribe", "translate", "verbatim", "translit", "codemix"}


@dataclass
class Transcript:
    text: str
    language_code: str | None
    mode: str


@traced("stt")
def transcribe(
    audio: bytes,
    *,
    filename: str = "audio.webm",
    content_type: str = "audio/webm",
    mode: str = "transcribe",
    language_code: str | None = None,
    keyterms: list[str] | None = None,
) -> Transcript:
    """mode='transcribe' -> text in spoken language; mode='translate' -> English text.
    keyterms (saaras:v4 only, <=50 terms, <=64 chars each) bias recognition, e.g. dish names."""
    if not audio:
        raise ValidationProblem("empty audio")
    if mode not in MODES:
        raise ValidationProblem(f"mode must be one of {sorted(MODES)}")

    s = get_settings()
    kwargs: dict = {"file": (filename, audio, content_type), "model": s.stt_model, "mode": mode}
    if language_code:
        kwargs["language_code"] = normalize(language_code)
    if keyterms and s.stt_model.startswith("saaras:v4"):
        kwargs["keyterms"] = [k[:64] for k in dict.fromkeys(keyterms) if k][:50]

    try:
        resp = get_client().speech_to_text.transcribe(**kwargs)
    except Exception as e:  # noqa: BLE001
        raise ProviderError("stt", str(e)) from e

    return Transcript(
        text=(getattr(resp, "transcript", "") or "").strip(),
        language_code=normalize(getattr(resp, "language_code", None)),
        mode=mode,
    )
