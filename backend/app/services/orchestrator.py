"""One voice turn: audio -> Saaras -> 105B (with tools) -> Bulbul.
The conversation state machine lives in the session dict:
CONTEXT -> MENU -> RECOMMEND -> CLARIFY -> WAITER -> LOG."""
import base64

from app.core.config import get_settings
from app.providers import llm, stt, tts
from app.providers.languages import name as lang_name, speech_language
from app.schemas.models import Dish, MealLog, VoiceTurnResponse
from app.services import nutrition, scoring, store

SYSTEM = """You are a table-side food companion for Indian restaurants.
Rules: reply in {lang}. At most 2 short sentences. Calories only as ranges.
Always end with one clear next step. Use tools for numbers; never invent them.
Current state: {state}. Dishes on the menu: {dishes}."""


def _tools(device_id: str, session: dict):
    dishes = [Dish(**x) for x in session.get("dishes", [])]
    specs = [
        llm.tool("get_profile", "User goal, diet, targets", {}),
        llm.tool("get_day_totals", "What the user has eaten today", {}),
        llm.tool("lookup_nutrition", "Nutrition estimate for a dish",
                 {"dish": {"type": "string"}, "preparation": {"type": "string",
                  "enum": ["home", "restaurant", "dhaba"]}}, ["dish"]),
        llm.tool("rank_menu", "Rank the current menu dishes for the user's goal", {}),
        llm.tool("log_meal", "Log what the user ate",
                 {"dish": {"type": "string"}, "portion": {"type": "number"}}, ["dish"]),
    ]

    def log_meal(dish: str, portion: float = 1.0):
        n = nutrition.lookup(dish)
        store.add_meal(device_id, MealLog(dish_name=dish, portion=portion, kcal_low=n.kcal_low,
                                          kcal_high=n.kcal_high, protein_g=n.protein_g))
        session["state"] = "LOG"
        return {"logged": dish, "portion": portion, "day": store.day_totals(device_id)}

    impls = {
        "get_profile": lambda: store.get_profile(device_id).model_dump(),
        "get_day_totals": lambda: store.day_totals(device_id),
        "lookup_nutrition": lambda dish, preparation="restaurant":
            nutrition.lookup(dish, preparation).model_dump(),
        "rank_menu": lambda: [r.model_dump() for r in scoring.rank(
            dishes, store.get_profile(device_id), store.day_totals(device_id))],
        "log_meal": log_meal,
    }
    return specs, impls


def handle_turn(audio: bytes, content_type: str, device_id: str, session_id: str,
                speak: bool = True) -> VoiceTurnResponse:
    session = store.get_session(session_id)
    keyterms = [x["name"] for x in session.get("dishes", [])] + \
               [x.get("name_original") for x in session.get("dishes", []) if x.get("name_original")]
    t = stt.transcribe(audio, content_type=content_type, mode="transcribe", keyterms=keyterms)

    profile = store.get_profile(device_id)
    reply_lang = speech_language(t.language_code, fallback=profile.language_code)
    system = SYSTEM.format(lang=lang_name(reply_lang), state=session.get("state"),
                           dishes=[x["name"] for x in session.get("dishes", [])][:40])
    history = session.get("history", [])[-8:]
    specs, impls = _tools(device_id, session)
    reply, _ = llm.run_tool_loop(
        [{"role": "system", "content": system}, *history, {"role": "user", "content": t.text}],
        specs, impls)
    reply = reply[: get_settings().voice_reply_max_chars]

    session["history"] = history + [{"role": "user", "content": t.text},
                                    {"role": "assistant", "content": reply}]
    store.save_session(session_id, device_id, session)

    audio_b64 = None
    if speak and reply:
        audio_b64 = base64.b64encode(tts.synthesize(reply, reply_lang).audio).decode()
    return VoiceTurnResponse(transcript=t.text, language_code=t.language_code, reply_text=reply,
                             reply_language=reply_lang, audio_b64=audio_b64,
                             state=session.get("state", "CONTEXT"))
