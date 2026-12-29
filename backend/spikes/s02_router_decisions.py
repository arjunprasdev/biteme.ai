"""B0 · s02 — Router candidates on the Decisions API: Clef vs Sarvam Prism.

POST /v2/systemone with a `choice` question over our 25 intents; returns probabilities, no text.
Doc: https://docs.sarvam.ai/api/token-factory/decisions-api

Go/no-go rule (recorded in HANDOFF-B0): adopt as router if top-1 accuracy ≥ 0.90 on the golden set
AND p95 latency ≤ 250 ms; otherwise heuristics → sarvam-105b fallback.

Run:  python s02_router_decisions.py
"""
from __future__ import annotations

import time

from _common import SpikeResult, client, pct

DOC = "https://docs.sarvam.ai/api/token-factory/decisions-api"
MODELS = ["clef", "sarvam-prism"]

INTENTS = {
    "recommend_home": "Wants a suggestion for what to cook or eat at home",
    "recommend_eat_out": "Wants a suggestion at a restaurant or from a menu they are looking at",
    "scan_menu": "Wants to photograph or upload a restaurant menu",
    "make_it_fit": "Asks how to make a specific dish fit their goal or budget",
    "compare": "Asks to compare two dishes or options",
    "what_if": "Asks what happens to today's numbers if they eat something",
    "resolve_nutrition": "Asks calories, protein or nutrients of a dish",
    "explain_dish": "Asks what a dish is or what is in it",
    "draft_log": "Says they ate or drank something and wants it logged",
    "confirm_log": "Confirms a pending meal log (yes, save it)",
    "delete_meal": "Wants to remove a logged meal",
    "get_day": "Asks how much they have eaten or have left today or on a date",
    "list_followups": "Asks about pending meal follow-ups or reminders",
    "answer_followup": "Answers what they actually ate for a follow-up",
    "dismiss_followup": "Wants to skip or dismiss a follow-up",
    "recall": "Asks what they ate in the past or at a place",
    "my_patterns": "Asks about their eating habits or patterns",
    "remember_preference": "States a lasting preference, dislike, allergy or diet",
    "get_profile": "Asks about their profile, goal or targets",
    "update_goal": "Wants to change goal or calorie/macro targets",
    "set_quiet_hours": "Wants to change when reminders can arrive",
    "navigate": "Wants to open a screen of the app",
    "open_camera": "Wants to open the camera",
    "undo": "Wants to undo the last action",
    "smalltalk": "Greeting, thanks or unrelated chat",
}

GOLDEN = [
    ("what should I cook tonight, something high protein", "recommend_home"),
    ("I'm at a cafe, what should I order from this menu", "recommend_eat_out"),
    ("let me scan the menu", "scan_menu"),
    ("can I make biryani fit my diet today", "make_it_fit"),
    ("which is better, idli or dosa", "compare"),
    ("if I have a samosa now will I go over", "what_if"),
    ("how many calories in a masala dosa", "resolve_nutrition"),
    ("what is in a bisi bele bath", "explain_dish"),
    ("I had two chapatis and dal for lunch", "draft_log"),
    ("yes save it", "confirm_log"),
    ("delete my breakfast entry", "delete_meal"),
    ("how much protein do I have left today", "get_day"),
    ("do I have any pending follow ups", "list_followups"),
    ("I ended up eating the paneer tikka", "answer_followup"),
    ("skip that reminder", "dismiss_followup"),
    ("what did I eat in Goa last month", "recall"),
    ("what are my late night eating habits", "my_patterns"),
    ("I don't eat mushrooms, remember that", "remember_preference"),
    ("what is my current goal", "get_profile"),
    ("change my goal to muscle gain", "update_goal"),
    ("don't send reminders after 10 pm", "set_quiet_hours"),
    ("open the habit garden", "navigate"),
    ("open camera", "open_camera"),
    ("undo that", "undo"),
    ("thanks, you're great", "smalltalk"),
    ("मुझे आज रात के खाने में क्या बनाना चाहिए", "recommend_home"),
    ("நான் இரண்டு இட்லி சாப்பிட்டேன்", "draft_log"),
    ("ಇವತ್ತು ಎಷ್ಟು ಕ್ಯಾಲೋರಿ ಉಳಿದಿದೆ", "get_day"),
    ("I want teriyaki noodles for dinner", "recommend_home"),
    ("log a cappuccino from third wave", "draft_log"),
]


def ask(c, model: str, text: str) -> tuple[str | None, float | None, float]:
    body = {"model": model, "state": text,
            "questions": {"intent": {"type": "choice",
                                     "instructions": "Which BiteMe.ai action does the user want?",
                                     "criteria": INTENTS}}}
    t0 = time.perf_counter()
    r = c.post("/v2/systemone", json=body)
    ms = (time.perf_counter() - t0) * 1000
    r.raise_for_status()
    ans = r.json()["answers"]["intent"]
    return ans.get("choice"), ans.get("confidence"), ms


def main() -> None:
    res = SpikeResult("s02_router_decisions")
    res.fact("decisions", "endpoint", "POST /v2/systemone", DOC, measured=False)
    res.fact("decisions", "choice options limit", "2–255", DOC, measured=False)
    with client(timeout=30) as c:
        for model in MODELS:
            print(f"\n== {model}")
            lat, correct, misses = [], 0, []
            for text, gold in GOLDEN:
                try:
                    choice, conf, ms = ask(c, model, text)
                    lat.append(ms)
                    if choice == gold:
                        correct += 1
                    else:
                        misses.append({"text": text, "gold": gold, "got": choice, "conf": conf})
                except Exception as e:
                    res.error(f"{model}: {text[:30]}", e)
            n = len(lat)
            acc = round(correct / n, 3) if n else None
            res.raw[f"{model}.misses"] = misses
            res.fact(model, "top-1 accuracy (30 golden)", acc, DOC)
            res.fact(model, "latency p50 ms", pct(lat, 50), DOC)
            res.fact(model, "latency p95 ms", pct(lat, 95), DOC)
            go = acc is not None and acc >= 0.90 and (pct(lat, 95) or 1e9) <= 250
            res.fact(model, "router go/no-go", "GO" if go else "NO-GO", DOC,
                     note="rule: acc≥0.90 and p95≤250 ms")
    res.save()


if __name__ == "__main__":
    main()
