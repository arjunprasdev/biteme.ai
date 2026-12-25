"""Two-way table-side translation: user -> waiter (spoken) and waiter -> user."""
import base64

from app.providers import stt, translate, tts
from app.providers.languages import normalize
from app.schemas.models import WaiterListenResponse, WaiterSpeakResponse


def speak_to_waiter(user_text: str, waiter_language: str) -> WaiterSpeakResponse:
    """Polite request in the waiter's language, spoken aloud by Bulbul."""
    waiter_language = normalize(waiter_language)
    tr = translate.translate(f"Excuse me. {user_text}", waiter_language, mode="modern-colloquial")
    speech = tts.synthesize(tr.text, waiter_language, pace=0.95)
    return WaiterSpeakResponse(text_for_waiter=tr.text, waiter_language=waiter_language,
                               audio_b64=base64.b64encode(speech.audio).decode())


def hear_waiter(audio: bytes, user_language: str, content_type: str = "audio/webm",
                keyterms: list[str] | None = None) -> WaiterListenResponse:
    """Saaras 'translate' mode gives English directly; then Mayura to the user's language."""
    user_language = normalize(user_language)
    t = stt.transcribe(audio, content_type=content_type, mode="translate", keyterms=keyterms)
    for_user = t.text
    if user_language != "en-IN" and t.text:
        for_user = translate.translate(t.text, user_language, source="en-IN").text
    return WaiterListenResponse(english=t.text, for_user=for_user, user_language=user_language)
