"""Prompt + template text for the live harness. Templates turn TOOL OUTPUT into words; they never invent a
number (every figure below is read from the tool's computed result)."""
from __future__ import annotations

from typing import Any

PROMPT_VERSION = "b4.1"

SYSTEM = """You are BiteMe.ai, a warm, concise food companion for adults in India and beyond.
Rules you must follow:
- You can act only through the provided tools. Never state a calorie, macro or nutrient number yourself:
  call resolve_nutrition / get_day / what_if / compare / recommend_meals and repeat only numbers they return.
- Recommendations are MEAL COMBOS. If the user names a dish, pass it as `anchor` to recommend_meals.
- Diet, allergies and avoided foods are hard limits (the tools enforce them; never suggest around them).
- A recommendation or a pick is not a meal log. To log, call draft_log; save only after the user confirms.
- Deleting history is irreversible: the app asks the user to confirm; never claim it was done unless the tool says so.
- Prefer calling independent tools in parallel. Keep replies to 1–3 short sentences; the app shows cards.
- Mention sources briefly when you cite numbers (e.g. "per INDB"). Use the user's language.
Today context: {today}
Known about the user: {facts}
Conversation so far (summary): {summary}"""

COMPACT = """Summarise this BiteMe.ai conversation for future turns in <= 120 words: the user's requests,
decisions, open drafts/ids, dishes discussed, stated preferences. No nutrient numbers. Plain text."""

ACKS = {
    "recommend_meals": "Looking at today's numbers and putting combos together…",
    "make_it_fit": "Working out how to make that fit…",
    "compare": "Comparing those two…",
    "what_if": "Adding that to today…",
    "resolve_nutrition": "Checking sources for that…",
    "explain_dish": "Looking that dish up…",
    "draft_log": "Got it — drafting your log…",
    "confirm_log": "Saving it…",
    "get_day": "Pulling up today…",
    "start_menu_review": "Reading the menu…",
}
DEFAULT_ACK = "On it…"


def ack_for(tool: str | None) -> str:
    return ACKS.get(tool or "", DEFAULT_ACK)


def _n(v: Any) -> str:
    try:
        return f"{round(float(v)):,}"
    except (TypeError, ValueError):
        return "?"


def template_reply(tool: str, ok: bool, data: dict | None, error: dict | None = None,
                   needs_confirmation: dict | None = None) -> str:
    """Fast-path reply from a single tool result."""
    if needs_confirmation:
        return needs_confirmation["prompt"]
    if not ok:
        code = (error or {}).get("code")
        if code == "menu_not_ready":
            return "Scan or paste the menu first, and I'll rank combos from it."
        if code == "timeout":
            return "That's taking longer than usual — I'll keep it in your activity so you can pick it up."
        if code == "not_implemented":
            return "I can't do that one yet."
        return (error or {}).get("message") or "Something went wrong there — try again?"
    d = data or {}
    if tool == "recommend_meals":
        card = d.get("card") or {}
        items = card.get("items") or []
        if not items:
            return "I couldn't find a combo that fits your diet right now — try another dish or slot."
        first = items[0]
        if first.get("is_anchor"):
            return (f"Here's {first['title']} first, then {len(items) - 1} more option"
                    f"{'s' if len(items) != 2 else ''} that fit your day.")
        if d.get("anchor_status") == "excluded":
            return f"That dish doesn't fit your diet settings, so here are {len(items)} close alternatives."
        return f"My top pick: {first['title']} ({_n(first['nutrition'].get('kcal'))} kcal). {len(items) - 1} more below."
    if tool == "get_day":
        c = d.get("card") or {}
        rem, tot = c.get("remaining") or {}, c.get("totals") or {}
        if "kcal" in rem:
            msg = f"You've had {_n(tot.get('kcal'))} kcal today; {_n(rem['kcal'])} kcal left"
            if "protein_g" in rem:
                msg += f" and {_n(rem['protein_g'])} g protein to go"
            return msg + "."
        return f"You've had {_n(tot.get('kcal'))} kcal today."
    if tool == "resolve_nutrition":
        n = d.get("nutrition") or {}
        return (f"{d.get('dish', 'That').capitalize()}: about {_n(n.get('kcal'))} kcal"
                f" and {_n(n.get('protein_g'))} g protein for {n.get('portion') or 'a serving'}"
                f" ({(d.get('card') or {}).get('label') or n.get('provenance')}).")
    if tool == "explain_dish":
        ing = [i["name"] for i in (d.get("ingredients") or [])[:5]]
        base = f"{d.get('dish', 'It').capitalize()} is a {d.get('cuisine') or ''} {d.get('family') or 'dish'}".replace("  ", " ")
        if ing:
            base += f" — mainly {', '.join(ing)}"
        if d.get("diet_note"):
            base += f". Note: {d['diet_note']}"
        return base + "."
    if tool == "compare":
        if d.get("better"):
            return f"For your goal, {d['better']} is the better pick right now."
        return "They're about even for your goal — pick the one you'll enjoy."
    if tool == "make_it_fit":
        if d.get("fits") and not d.get("changes"):
            return f"{d.get('dish', 'It').capitalize()} already fits today."
        if d.get("changes"):
            return "To fit: " + "; ".join(d["changes"][:3]) + "."
        return "That one is hard to fit today — want alternatives?"
    if tool == "what_if":
        over = d.get("over_targets") or []
        rem = (d.get("remaining_after") or {}).get("kcal")
        if over:
            return f"That would take you over on {', '.join(over)}."
        return f"That fits — you'd still have {_n(rem)} kcal left." if rem is not None else "That fits today."
    if tool == "draft_log":
        if d.get("status") == "succeeded":
            return "Here's your draft — tap Save if it looks right."
        return "I'm still working on that log; it'll show up in a moment."
    if tool == "confirm_log":
        return f"Logged {', '.join(d.get('items') or []) or 'your meal'}."
    if tool == "undo":
        return "Done — undone."
    if tool == "navigate":
        return "Opening it."
    if tool == "open_camera":
        return "Camera's ready."
    if tool == "list_followups":
        n = len(d.get("followups") or [])
        return f"You have {n} pending follow-up{'s' if n != 1 else ''}." if n else "No pending follow-ups."
    if tool == "get_profile":
        g = d.get("goal") or {}
        return f"Your goal is {str(g.get('type', 'not set')).replace('_', ' ')}."
    return "Done."


# ---------------------------------------------------------------- B7: voice
LANGUAGE_NAMES = {"en-IN": "English", "hi-IN": "Hindi", "ta-IN": "Tamil", "kn-IN": "Kannada", "te-IN": "Telugu",
                  "ml-IN": "Malayalam", "bn-IN": "Bengali", "mr-IN": "Marathi", "gu-IN": "Gujarati",
                  "pa-IN": "Punjabi", "od-IN": "Odia"}
REVERSIBLE_VOICE_TOOLS = {"confirm_log", "choose_dish", "delete_meal", "update_goal", "set_quiet_hours",
                          "answer_followup", "dismiss_followup", "remember_preference", "forget_preference",
                          "set_location"}
UNDO_HINT = " Say “undo” to take it back."


def channel_rules(channel: str | None, language: str | None) -> str:
    """Appended to the system prompt. Voice replies are spoken: short, no markdown, no lists."""
    out = ""
    lang = language or "en-IN"
    if not lang.startswith("en"):
        out += (f"\nReply in {LANGUAGE_NAMES.get(lang, lang)}. Keep dish names as the user said them and keep "
                f"numbers as digits exactly as the tools return them.")
    if channel == "voice":
        out += ("\nVoice mode: your reply is spoken aloud. Use 1–2 short sentences, no markdown, no lists, no "
                "emoji. The screen shows the cards, so do not read lists out.")
    return out


def voice_reply(tool: str, ok: bool, data: dict | None, error: dict | None = None,
                needs_confirmation: dict | None = None, *, hints: dict | None = None) -> str:
    """Spoken fast-path reply (English; translated afterwards). Same rule as template_reply: every number is
    read from the tool result. Reversible writes end with an undo hint (the screen also shows the Undo card)."""
    hints = hints or {}
    d = data or {}
    if ok and not needs_confirmation:
        if tool == "choose_dish":
            name = hints.get("title") or ((d.get("reminder") or {}).get("chosen") or {}).get("name") or "that one"
            return f"Great — {name} it is. I'll check in later to see what you actually had." + UNDO_HINT
        if tool == "draft_log" and d.get("status") == "succeeded":
            names = [i.get("name") for i in ((d.get("card") or {}).get("items") or []) if i.get("name")]
            what = ", ".join(names[:4]) if names else "your meal"
            kcal = sum(float((i.get("nutrition") or {}).get("kcal") or 0)
                       for i in ((d.get("card") or {}).get("items") or []))
            return f"I've drafted {what}" + (f", about {_n(kcal)} kcal" if kcal else "") + ". Shall I save it?"
        if tool == "delete_meal":
            return "Removed that meal." + UNDO_HINT
        if tool == "update_goal":
            return "Updated your goal." + UNDO_HINT
        if tool == "set_quiet_hours":
            return "Quiet hours updated." + UNDO_HINT
        if tool == "dismiss_followup":
            return "Skipped that follow-up." + UNDO_HINT
        if tool == "answer_followup":
            return "Thanks — I've logged what you had." + UNDO_HINT
        if tool == "recommend_meals":
            base = template_reply(tool, ok, data, error, needs_confirmation)
            items = ((d.get("card") or {}).get("items") or [])
            return base + (" Say “the second one” to pick another." if len(items) > 1 else "")
    text = template_reply(tool, ok, data, error, needs_confirmation)
    if needs_confirmation:
        return text + " Say “yes” to confirm or “no” to cancel."
    if ok and tool in REVERSIBLE_VOICE_TOOLS:
        text += UNDO_HINT
    return text
