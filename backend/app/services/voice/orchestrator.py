"""One voice turn: Saaras STT -> (translate to English) -> intent -> shared handler -> reply ->
(translate back) -> Bulbul TTS. The card returned is the same Envelope/Today shape the UI already renders."""
from __future__ import annotations

import base64
import logging
import re

from app.db.repos import Repos
from app.providers.sarvam import SarvamClient
from app.services.intake.parser import parse_meal_text
from app.services.intake.service import today
from app.services.recommendation.home import HomeRequest, home_recommend

log = logging.getLogger("voice")
# Bulbul speaks these 11; Saaras understands 22. Other languages get a translated text reply + English audio.
TTS_LANGS = {"en-IN", "hi-IN", "bn-IN", "gu-IN", "kn-IN", "ml-IN", "mr-IN", "od-IN", "pa-IN", "ta-IN", "te-IN"}

INTENT_SYSTEM = (
    "Classify a food-assistant voice request. Return JSON {\"intent\": one of [home_meal, log_meal, intake_query, "
    "menu_scan, smalltalk], \"text\": the part of the request relevant to that intent}. home_meal = wants to eat/cook "
    "something or wants meal ideas. log_meal = says what they already ate/drank. intake_query = asks about today's "
    "calories/protein/progress. menu_scan = wants help with a restaurant menu.")

SMALLTALK_SYSTEM = ("You are BiteMe.ai, a warm, concise food companion for Indian users. Reply in at most two short "
                    "sentences. Never give medical diagnoses.")


def classify_heuristic(t: str) -> str:
    s = t.lower()
    if re.search(r"\b(i (had|ate|drank)|just (had|ate)|log)\b", s):
        return "log_meal"
    if re.search(r"\b(how many|calories left|how much|progress|today so far|protein (today|left))\b", s):
        return "intake_query"
    if re.search(r"\b(menu|restaurant|order)\b", s):
        return "menu_scan"
    if re.search(r"\b(cook|make|eat|craving|suggest|dinner|lunch|breakfast|snack)\b", s):
        return "home_meal"
    return "smalltalk"


def speak_envelope(env: dict) -> str:
    best = (env.get("tiers") or {}).get("best") or []
    if not best:
        return "I couldn't find good options for that. Try telling me a dish or a few ingredients."
    top = best[0]
    n = top["nutrition"]
    s = f"{env['headline']}. Top pick: {top['name']}, about {round(n['kcal'])} calories and {round(n['protein_g'])} grams of protein."
    if top.get("reasons"):
        s += f" {top['reasons'][0].capitalize()}."
    if len(best) > 1:
        s += f" Also great: {best[1]['name']}."
    if top.get("tweaks"):
        s += f" Tip: {top['tweaks'][0].lower()}."
    return s


async def handle_text(repos: Repos, sarvam: SarvamClient | None, user_id: str, text_en: str) -> dict:
    intent, payload = None, text_en
    if sarvam is not None:
        try:
            d = await sarvam.chat_json(INTENT_SYSTEM, text_en, max_tokens=200)
            intent, payload = d.get("intent"), d.get("text") or text_en
        except Exception as e:  # noqa: BLE001
            log.warning("intent llm failed", extra={"data": {"err": str(e)}})
    intent = intent if intent in ("home_meal", "log_meal", "intake_query", "menu_scan", "smalltalk") else classify_heuristic(text_en)

    if intent == "home_meal":
        env = (await home_recommend(repos, sarvam, user_id, HomeRequest(text=payload))).model_dump(mode="json")
        return {"intent": intent, "reply_en": speak_envelope(env), "card": {"type": "reco", "envelope": env}}
    if intent == "log_meal":
        items, slot = await parse_meal_text(repos, sarvam, payload)
        if not items:
            return {"intent": intent, "reply_en": "I didn't catch what you ate. Could you say it again?", "card": None}
        kcal = round(sum(i.nutrition.kcal for i in items))
        names = ", ".join(f"{i.matched_name or i.name}" for i in items[:4])
        return {"intent": intent, "reply_en": f"Got it: {names}. That's about {kcal} calories. Tap confirm to log it.",
                "card": {"type": "log_confirm", "slot": slot, "items": [i.model_dump() for i in items]}}
    if intent == "intake_query":
        t = await today(repos, user_id)
        c, tg = t["consumed"], t["targets"]
        left = max(0, round(t["remaining"]["kcal"]))
        reply = (f"So far today you've had {round(c['kcal'])} of {round(tg['kcal'])} calories and "
                 f"{round(c['protein_g'])} of {round(tg['protein_g'])} grams of protein. About {left} calories left.")
        return {"intent": intent, "reply_en": reply, "card": {"type": "intake", "today": t}}
    if intent == "menu_scan":
        return {"intent": intent, "reply_en": "Sure — snap the menu and I'll pick your best options.",
                "card": {"type": "action", "action": "open_scan"}}
    reply = "I'm here to help you eat well. Ask me what to cook, tell me what you ate, or scan a menu."
    if sarvam is not None:
        try:
            reply = await sarvam.chat([{"role": "system", "content": SMALLTALK_SYSTEM},
                                       {"role": "user", "content": text_en}], max_tokens=120)
            reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.S).strip() or reply
        except Exception:  # noqa: BLE001
            pass
    return {"intent": "smalltalk", "reply_en": reply, "card": None}


async def voice_turn(repos: Repos, sarvam: SarvamClient, user_id: str, *, audio: bytes, mime: str,
                     language_hint: str | None, want_audio: bool = True) -> dict:
    stt = await sarvam.stt(audio, filename="turn." + ("wav" if "wav" in mime else "webm"), mime=mime,
                           language_code=language_hint or "unknown")
    if not stt.transcript:
        return {"transcript": "", "language": stt.language_code, "intent": None,
                "reply_text": "I didn't hear anything — try again?", "card": None, "audio_b64": None}
    lang = stt.language_code if stt.language_code and stt.language_code != "unknown" else (language_hint or "en-IN")
    text_en = stt.transcript if lang == "en-IN" else await sarvam.translate(stt.transcript, source=lang, target="en-IN")
    res = await handle_text(repos, sarvam, user_id, text_en)
    reply = res["reply_en"] if lang == "en-IN" else await sarvam.translate(res["reply_en"], source="en-IN", target=lang)
    audio_b64 = None
    if want_audio:
        try:
            speak_lang = lang if lang in TTS_LANGS else "en-IN"
            speak_text = reply if speak_lang == lang else res["reply_en"]
            audio_b64 = base64.b64encode(await sarvam.tts(speak_text, language_code=speak_lang)).decode()
        except Exception as e:  # noqa: BLE001
            log.warning("tts failed", extra={"data": {"err": str(e)}})
    return {"transcript": stt.transcript, "transcript_en": text_en, "language": lang, "intent": res["intent"],
            "reply_text": reply, "reply_text_en": res["reply_en"], "card": res["card"], "audio_b64": audio_b64,
            "audio_mime": "audio/mpeg"}
