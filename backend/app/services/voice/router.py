"""Intent router (ARCHITECTURE.md §9.2) using Prism choice with calibrated confidence."""
from app.providers import decisions

INTENTS = {
    "menu_scan": "User wants to scan, photograph or upload a restaurant menu, or asks what to order from a menu they are looking at",
    "menu_question": "User asks a follow-up about the dishes just recommended (which has more protein, is X healthy, compare dishes)",
    "home_meal": "User asks what to cook or eat at home, or names a dish they want to make at home",
    "log_meal": "User tells what they already ate or wants to log a meal",
    "intake_query": "User asks how much they have eaten today, calories left, or progress on their goal",
    "goal_change": "User wants to change their health goal or targets",
    "other": "Greeting, small talk or anything else about food and health",
}


def route(text: str, has_recommendation: bool) -> tuple[str, float]:
    state = {"utterance": text, "has_recent_recommendations": has_recommendation}
    try:
        a = decisions.decide(state, {"intent": decisions.choice("What does the user want?", INTENTS)})["intent"]
        intent = a.get("choice") or "other"
        p = float((a.get("probabilities") or {}).get(intent, a.get("confidence") or 0))
        return intent, p
    except Exception:  # noqa: BLE001
        t = text.lower()
        if any(w in t for w in ("menu", "scan", "photo", "order")):
            return "menu_scan", 0.6
        return "other", 0.5
