"""One voice turn: Saaras STT -> preserve/transliterate input -> intent -> shared handler -> reply ->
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
# For languages without Bulbul support, keep the translated text rather than speaking another language.
TTS_LANGS = {"en-IN", "hi-IN", "bn-IN", "gu-IN", "kn-IN", "ml-IN", "mr-IN", "od-IN", "pa-IN", "ta-IN", "te-IN"}

INTENT_SYSTEM = (
    "Understand this food request, including mixed-language and transliterated dish names. Distinguish planning from actual consumption. Never classify a planned meal as eaten. Preserve food names exactly, portions, constraints and negations. Classify the request. Return JSON {\"intent\": one of [home_meal, log_meal, food_question, intake_query, "
    "menu_scan, smalltalk], \"text\": the part of the request relevant to that intent}. For food_question return only named foods and quantities, not the question. food_question = asks about nutrients in a specific food, not daily totals. home_meal = wants to eat/cook "
    "something or wants meal ideas. log_meal = says what they already ate/drank. intake_query = asks about today's "
    "calories/protein/progress. menu_scan = wants help with a restaurant menu.")

SMALLTALK_SYSTEM = ("You are BiteMe.ai, a warm, concise food companion for Indian users. Reply in at most two short "
                    "sentences. Listen for the person’s actual question. Answer in English, warmly and without judgement. Never invent past meals, nutrient values or medical claims.")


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
    s = f"{env['headline']}. I’d go with {top['name']}: about {round(n['kcal'])} calories and {round(n['protein_g'])} grams of protein."
    if top.get("provenance") == "estimate":
        s += " Those numbers are an estimate for a typical serving."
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
    intent = intent if intent in ("home_meal", "log_meal", "food_question", "intake_query", "menu_scan", "smalltalk") else classify_heuristic(text_en)

    if intent == "home_meal":
        # Seed the recommendation request with the classifier's exact food phrase so a model
        # cannot replace a romanised name such as "daal" with a translated synonym.
        env = (await home_recommend(repos, sarvam, user_id,
                                    HomeRequest(text=text_en, dishes=[payload] if payload.strip() else []))).model_dump(mode="json")
        return {"intent": intent, "reply_en": speak_envelope(env), "card": {"type": "reco", "envelope": env}}
    if intent == "food_question":
        items, _ = await parse_meal_text(repos, sarvam, payload)
        facts = []
        for item in items[:4]:
            if item.nutrition.kcal <= 0:
                facts.append(f"I don’t have a reliable nutrition estimate for {item.name}.")
                continue
            source = {"indb": "an INDB reference", "demo": "a demo value",
                      "estimate": "an AI estimate"}.get(item.provenance, "the recorded nutrition")
            n = item.nutrition
            facts.append(f"For {item.servings:g} serving(s) of {item.name}, {source} gives about "
                         f"{n.kcal:g} kcal, {n.protein_g:g} g protein, {n.carbs_g:g} g carbs, "
                         f"{n.fat_g:g} g fat and {n.fibre_g:g} g fibre.")
        return {"intent": intent, "reply_en": " ".join(facts) or "Which dish and portion did you have in mind?",
                "card": None}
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


async def conversation_turn(repos: Repos, sarvam: SarvamClient | None, user_id: str, transcript: str, *,
                            input_language: str, output_language: str | None, want_audio: bool) -> dict:
    target = output_language if output_language and output_language != "auto" else input_language
    # Preserve the user's food words for search. English/romanised words such as "daal" must not
    # be translated into a different canonical food. This legacy path keeps the transcript unchanged.
    text_en = transcript
    result: dict = (await handle_text(repos, sarvam, user_id, text_en) if transcript else
              {"intent": None, "reply_en": "I didn’t catch that. Would you like to try once more?", "card": None})
    reply = result["reply_en"]
    if sarvam and target != "en-IN":
        reply = await sarvam.translate(reply, source="en-IN", target=target)
    audio_b64 = None
    if want_audio and sarvam and target in TTS_LANGS:
        try:
            audio_b64 = base64.b64encode(await sarvam.tts(reply, language_code=target)).decode()
        except Exception as exc:
            log.warning("tts failed", extra={"data": {"err": str(exc)}})
    return {"transcript": transcript, "transcript_en": text_en, "language": input_language,
            "reply_language": target, "intent": result["intent"], "reply_text": reply,
            "reply_text_en": result["reply_en"], "card": result["card"], "audio_b64": audio_b64,
            "audio_mime": "audio/mpeg"}


async def voice_turn(repos: Repos, sarvam: SarvamClient, user_id: str, *, audio: bytes, mime: str,
                     language_hint: str | None, want_audio: bool = True) -> dict:
    stt = await sarvam.stt(audio, filename="turn." + ("wav" if "wav" in mime else "webm"), mime=mime,
                           language_code="unknown")
    detected = stt.language_code
    if not detected or detected == "unknown":
        detected = await sarvam.detect_language(stt.transcript) if stt.transcript else "en-IN"
    return await conversation_turn(repos, sarvam, user_id, stt.transcript, input_language=detected,
                                   output_language=language_hint, want_audio=want_audio)
