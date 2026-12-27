"""One voice turn: Saaras -> intent router -> service -> Envelope -> Bulbul.
UI and voice share services and the Envelope contract (ARCHITECTURE.md §9)."""
import json
import logging

from app.db.repos import recos, users, voice
from app.domain.models import Action, Card, Envelope
from app.providers import llm, stt, tts
from app.providers.languages import name as lang_name, speech_language
from app.services.habit import context
from app.services.recommendation import presenter
from app.services.voice.router import route

log = logging.getLogger(__name__)

STYLE = ("You are BiteMe, a warm, upbeat food companion for Indian diners. Reply in {lang}. At most 2 short "
         "sentences. Give calories only as ranges. End with one clear next step. Never give medical advice.")


def _speak(env: Envelope, speak: bool) -> Envelope:
    if speak and env.speech_text:
        try:
            env.audio_b64 = tts.synthesize(env.speech_text, env.language_code).b64
        except Exception:  # noqa: BLE001
            log.exception("tts failed; returning text only")
    return env


def _translate_speech(text: str, lang: str) -> str:
    if lang == "en-IN":
        return text
    try:
        from app.providers.translate import translate
        return translate(text, lang, source="en-IN")
    except Exception:  # noqa: BLE001
        return text


def handle_turn(user_id: str, audio: bytes, content_type: str, voice_session_id: str | None,
                speak: bool = True) -> Envelope:
    vs = voice.get_or_create(user_id, voice_session_id)
    reco_id = str(vs["recommendation_session_id"]) if vs.get("recommendation_session_id") else None
    reco = presenter.card_data(user_id, reco_id) if reco_id else None
    keyterms = [i.name for i in (reco.best + reco.better + reco.good)] if reco else []
    t = stt.transcribe(audio, content_type=content_type, keyterms=keyterms)
    ctx = context.build(user_id)
    lang = speech_language(t.language_code, fallback=ctx.language_code)
    intent, p = route(t.text, bool(reco)) if t.text else ("other", 0.0)
    history = list(vs.get("history") or [])
    sess = {"voice_session_id": str(vs["id"]), "intent": intent, "confidence": round(p, 2)}

    if not t.text:
        env = Envelope(speech_text="I didn't catch that. Could you say it again?", expects_reply=True)
    elif p < 0.55 and intent != "other":
        env = Envelope(speech_text=_translate_speech("Did you want me to scan a menu, or help with something else?", lang),
                       cards=[Card(type="clarify", data={"options": ["Scan a menu", "What's left today?", "Something else"]})],
                       expects_reply=True)
    elif intent == "menu_scan":
        env = Envelope(speech_text=_translate_speech("Show me the menu. Snap each page, then tap done.", lang),
                       actions=[Action(type="open_camera", payload={"voice_session_id": str(vs["id"])})])
    elif intent == "menu_question" and reco:
        env = _menu_question(t.text, reco, ctx, lang)
    elif intent == "intake_query":
        env = _intake(ctx, lang)
    elif intent in ("home_meal", "log_meal", "goal_change"):
        env = _general(t.text, ctx, lang, note="Home meal ideas and meal logging are coming in the next update. "
                                                "Help briefly in words for now.")
    else:
        env = _general(t.text, ctx, lang)

    env.language_code = lang
    env.transcript = t.text
    env.session = {**env.session, **sess}
    history += [{"role": "user", "content": t.text}, {"role": "assistant", "content": env.speech_text or ""}]
    voice.save(str(vs["id"]), intent, lang, history, None)
    users.add_event(user_id, "voice_turn", {"intent": intent, "lang": lang})
    return _speak(env, speak)


def _menu_question(text, reco, ctx, lang) -> Envelope:
    items = [{"name": i.name, "bucket": i.bucket, "kcal": [i.nutrition.kcal_low, i.nutrition.kcal_high],
              "protein_g": i.nutrition.protein_g, "fat_g": i.nutrition.fat_g}
             for i in (reco.best + reco.better + reco.good)][:15]
    reply = llm.chat_text(STYLE.format(lang=lang_name(lang)) +
                          f" Use only these dishes and numbers: {json.dumps(items, ensure_ascii=False)}. "
                          f"User goal: {ctx.goal_type}; meal budget {ctx.meal_budget['kcal']} kcal.", text)
    return Envelope(speech_text=reply, cards=[Card(type="recommendation", data=reco.model_dump())], expects_reply=True,
                    session={"recommendation_session_id": reco.session_id})


def _intake(ctx, lang) -> Envelope:
    t = ctx.targets
    data = {"today": ctx.today, "targets": t.model_dump() if t else None, "remaining": ctx.remaining,
            "meal_slot": ctx.meal_slot, "meal_budget": ctx.meal_budget}
    msg = (f"You've had about {int(ctx.today.get('kcal', 0))} calories today, so around "
           f"{int(ctx.remaining['kcal'])} are left. For {ctx.meal_slot}, aim for about {int(ctx.meal_budget['kcal'])}.")
    return Envelope(speech_text=_translate_speech(msg, lang), cards=[Card(type="intake_summary", data=data)])


def _general(text, ctx, lang, note: str = "") -> Envelope:
    sys = STYLE.format(lang=lang_name(lang)) + f" User goal: {ctx.goal_type or 'not set'}; diet {ctx.diet}. {note}"
    return Envelope(speech_text=llm.chat_text(sys, text, max_tokens=300), expects_reply=True)


def recommendation_turn(user_id: str, sid: str, voice_session_id: str | None, speak: bool) -> Envelope | None:
    """Called when a voice-triggered scan finishes: speak the top pick and attach the card."""
    ctx = context.build(user_id)
    vs = voice.get_or_create(user_id, voice_session_id)
    lang = vs.get("language_code") or ctx.language_code
    env = presenter.envelope(user_id, sid, speech_language(lang))
    if not env:
        return None
    voice.save(str(vs["id"]), "RECOMMEND", None, list(vs.get("history") or []), sid)
    if env.language_code != "en-IN":
        env.speech_text = _translate_speech(env.speech_text or "", env.language_code)
    env.session = {**env.session, "voice_session_id": str(vs["id"])}
    return _speak(env, speak)
