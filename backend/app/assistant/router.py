"""Router (v3.1 §2.2): heuristics → Decisions API (opt-in) → orchestrator (sarvam-105b fallback).

`route(text, working)` returns a `Route`:
* `fast=True`  → exactly one tool with complete args; the turn runs that tool + a template reply
  (no model round trip). Only when the heuristic is confident AND all required slots were extracted.
* `fast=False` → the orchestrator loop handles it; `intent`/`hints` are passed as planning hints.

Decisions API (`POST /v2/systemone`, clef/prism) is used only when `BITEME_ROUTER_MODE=decisions` (B0 s02
go/no-go still PENDING, so the default is `heuristics`). It returns an intent, not slots: it may only
promote slot-free intents to the fast path; anything needing free-text args goes to the orchestrator
with the intent as a hint. The "105B fallback" is the orchestrator itself (it plans with tools), which
avoids an extra classification round trip.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any

SLOTS = ("breakfast", "lunch", "snack", "dinner")
SCREENS = {"today": "today", "home": "today", "dashboard": "today", "cook": "cook", "kitchen": "cook",
           "eat out": "eat_out", "restaurant": "eat_out", "garden": "garden", "habit garden": "garden",
           "habits": "garden", "voice": "voice", "voice lounge": "voice", "lounge": "voice", "profile": "profile",
           "settings": "profile", "history": "history", "log": "history"}
FAST_CONF = 0.85

# Decisions API criteria (same 25 intents as B0 s02) → tool, and which ones need no slots.
INTENTS: dict[str, str] = {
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
SLOT_FREE = {"get_day": "get_day", "list_followups": "list_followups", "get_profile": "get_profile",
             "open_camera": "open_camera", "undo": "undo", "scan_menu": "open_camera"}


@dataclass
class Route:
    intent: str
    confidence: float
    source: str                         # heuristic | decisions | none
    tool: str | None = None
    args: dict[str, Any] = field(default_factory=dict)
    fast: bool = False
    reply: str | None = None            # smalltalk template (no tool)
    hints: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict:
        return dict(self.__dict__)


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().strip(".!?").strip())


def _slot(t: str) -> str | None:
    for s in SLOTS:
        if re.search(rf"\b{s}\b", t):
            return s
    if re.search(r"\b(tonight|night)\b", t):
        return "dinner"
    if re.search(r"\b(morning)\b", t):
        return "breakfast"
    return None


_DISH_TAIL = re.compile(r"\s+(for|at|in|tonight|today|now|right now|please|this)\b.*$")


def _dish(s: str) -> str:
    s = _DISH_TAIL.sub("", s.strip())
    s = re.sub(r"^(a|an|some|the|to (eat|have|cook|make|order))\s+", "", s)
    s = re.sub(r"^(eat|have|cook|make|order)\s+", "", s)
    return _clean(s)


def heuristic(text: str, working: dict | None = None) -> Route:
    working = working or {}
    raw = _clean(text)
    t = raw.lower()
    R = Route
    if not t:
        return R("smalltalk", 1.0, "heuristic", reply="I'm listening — what would you like to eat or log?")

    if re.fullmatch(r"(please )?(undo|undo (that|it|this|the last (one|action))|take (that|it) back)", t):
        return R("undo", 0.97, "heuristic", "undo", {}, True)
    if re.fullmatch(r"(please )?(open|show|launch)( the| my)? camera", t):
        return R("open_camera", 0.97, "heuristic", "open_camera", {}, True)
    if re.fullmatch(r"(let me |i want to |i'll )?(scan|photograph|upload)( the| a| this)? menu", t):
        return R("scan_menu", 0.95, "heuristic", "open_camera", {}, True)
    m = re.fullmatch(r"(please )?(open|show|go to|take me to)( the| my)? (.+?)( screen| page| tab)?", t)
    if m and m.group(4) in SCREENS:
        return R("navigate", 0.95, "heuristic", "navigate", {"screen": SCREENS[m.group(4)]}, True)

    if (working.get("open_draft_id") and
            re.fullmatch(r"(yes|yeah|yep|ok|okay|sure|confirm|correct|right)?[, ]*(save|log|add|confirm)?( it| that| this)?( please)?",
                         t) and t):
        return R("confirm_log", 0.92, "heuristic", "confirm_log", {"draft_id": working["open_draft_id"]}, True)

    if re.search(r"\b(how much|how many|what('s| is)?)\b.*\b(left|remaining)\b", t) or \
            re.fullmatch(r"how am i doing( today)?|(show )?(my )?(today|day) (so far|summary)", t):
        return R("get_day", 0.92, "heuristic", "get_day", {}, True)
    if re.search(r"\b(follow[- ]?ups?|pending reminders?)\b", t) and not re.search(r"\b(skip|dismiss)\b", t):
        return R("list_followups", 0.9, "heuristic", "list_followups", {}, True)
    if re.fullmatch(r"what('s| is) my (current )?(goal|target|targets|profile)", t):
        return R("get_profile", 0.93, "heuristic", "get_profile", {}, True)

    m = re.fullmatch(r"how (many|much) (calories|kcal|protein|carbs|fat|fibre|fiber)( are| is)? (there )?in (an? |one |a plate of |a cup of )?(.+)", t)
    if m:
        return R("resolve_nutrition", 0.92, "heuristic", "resolve_nutrition", {"dish": _dish(m.group(6))}, True)
    m = re.fullmatch(r"what('s| is) (in )?(an? )?(.+?)( made of)?", t)
    if m and (m.group(2) or m.group(5)) and len(m.group(4)) <= 60:
        return R("explain_dish", 0.88, "heuristic", "explain_dish", {"dish": _dish(m.group(4))}, True)
    m = re.fullmatch(r"(compare|which is (better|healthier),?) (.+?) (vs\.?|versus|or|and|with) (.+)", t)
    if m:
        return R("compare", 0.9, "heuristic", "compare", {"a": _dish(m.group(3)), "b": _dish(m.group(5))}, True)
    m = re.fullmatch(r"(can i|how (can|do) i) (make|fit) (an? )?(.+?) (fit|into|in)( my)?( diet| goal| plan| budget| today)?( .*)?", t)
    if m:
        return R("make_it_fit", 0.88, "heuristic", "make_it_fit", {"dish": _dish(m.group(5))}, True)

    m = re.fullmatch(r"(i (just )?(had|ate|drank)|log|add) (.+)", t)
    if m and not re.search(r"\b(tomorrow|will|going to)\b", t):
        args: dict[str, Any] = {"text": raw if m.group(1).startswith("i") else m.group(4)}
        if s := _slot(t):
            args["slot"] = s
        return R("draft_log", 0.9, "heuristic", "draft_log", args, True)

    eat_out = bool(re.search(r"\b(restaurant|menu|order|cafe|café|eating out|eat out)\b", t))
    m = re.fullmatch(r"(i (really )?(want|would like|feel like|am craving)|i'd (really )?like|i'm craving|i crave|craving|give me|suggest|recommend)( to (eat|have|cook|make|order))?( some| a| an)? (.+)", t)
    if m:
        anchor = _dish(m.group(m.lastindex))
        if anchor.startswith("to ") or re.match(r"(lose|gain|log|change|set|know|see|delete|remove)\b", anchor):
            return Route("unknown", 0.0, "none")          # "I want to lose weight" → orchestrator
        generic = re.fullmatch(r"(something|anything|food|a meal|meal|ideas?|options?)( .*)?", anchor or "") or \
            anchor in SLOTS or not anchor
        args = {"context": "restaurant" if eat_out else "home"}
        if s := _slot(t):
            args["slot"] = s
        if not generic:
            args["anchor"] = anchor
        if eat_out:
            return Route("recommend_eat_out", 0.8, "heuristic", hints={"args": args})
        return R("recommend_home", 0.9, "heuristic", "recommend_meals", args, True)
    if re.search(r"\bwhat (should|can|could) i (eat|cook|have|make|order)\b", t) or \
            re.fullmatch(r"(suggest|recommend)( me)?( something| a meal| meals| food)?( for \w+)?", t):
        args = {"context": "restaurant" if eat_out else "home"}
        if s := _slot(t):
            args["slot"] = s
        if eat_out:
            return Route("recommend_eat_out", 0.8, "heuristic", hints={"args": args})
        return R("recommend_home", 0.9, "heuristic", "recommend_meals", args, True)

    if re.fullmatch(r"(hi|hello|hey|namaste|thanks|thank you|thank you so much|good (morning|evening|night)|ok(ay)?)( there)?( biteme)?", t):
        return R("smalltalk", 0.95, "heuristic", fast=True,
                 reply="Happy to help! Ask me what to eat, or tell me what you had.")
    return Route("unknown", 0.0, "none")


class Router:
    def __init__(self, decisions=None, mode: str | None = None):
        self.mode = mode or os.environ.get("BITEME_ROUTER_MODE", "heuristics")
        self.decisions = decisions

    def route(self, text: str, working: dict | None = None) -> Route:
        r = heuristic(text, working)
        if r.fast and r.confidence >= FAST_CONF:
            return r
        if self.mode == "decisions" and self.decisions is not None and r.intent in ("unknown",):
            try:
                choice, conf = self.decisions.choose(text, INTENTS, "Which BiteMe.ai action does the user want?")
            except Exception:                                    # noqa: BLE001 — router must never block a turn
                return r
            conf = float(conf or 0)
            if choice in SLOT_FREE and conf >= FAST_CONF:
                return Route(choice, conf, "decisions", SLOT_FREE[choice], {}, True)
            if choice:
                return Route(choice, conf, "decisions", hints={"intent": choice})
        return r
