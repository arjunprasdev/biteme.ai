"""Conversational references for voice (B7), resolved from conversation_state.working before the router.

    "I'll have the second one" / "the 2nd one" / "number two"  → choose_dish(last_reco item #2)  (+ ui.highlight)
    "log it" / "I had that" / "log the second one"             → draft_log(title of the chosen / named item)
    "make it half" / "double it" / "make it a half portion"     → draft_log(open draft, every portion × factor)
    "actually lunch" / "make it lunch, not dinner"              → draft_log(open draft, slot=lunch)
    "undo that"                                                  → router fast path (undo {})
Returns a fast `Route` (tool + complete args) or None (router/orchestrator decide). Works on the English
gloss (`text_en`) of non-English utterances. Deterministic: no model call, no numbers invented — scaling a
draft rebuilds the TEXT with scaled portions and the resolver recomputes nutrition.
"""
from __future__ import annotations

import re
from typing import Any, Callable

from app.assistant.router import SLOTS, Route

ORDINALS = {"first": 1, "1st": 1, "one": 1, "second": 2, "2nd": 2, "two": 2, "third": 3, "3rd": 3, "three": 3,
            "fourth": 4, "4th": 4, "four": 4, "fifth": 5, "5th": 5, "five": 5, "top": 1}
_ORD = r"(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|top|last)"
_PICK = re.compile(rf"^(ok(ay)?,? )?((i'?ll|i will|let'?s|lets) (have|take|go with|do|get)|i want|give me|pick|choose|"
                   rf"select|take|go with|i'?d like)? ?(the )?(?:{_ORD}( one| option| combo| pick)?|"
                   rf"(number|option|no\.?) (one|two|three|four|five|\d))( please)?$")
_LOG_IT = re.compile(rf"^(please )?(log|save|add|record) (it|that|this|that one|this one|the (?P<ord>{_ORD}) one)"
                     rf"( for (?P<slot>breakfast|lunch|snack|dinner))?( please)?$|^i (had|ate) (that|it|that one)$")
_SCALE = re.compile(r"^(please )?(make it|change it to|only|just)? ?(a )?(?P<f>half|quarter|double|twice|"
                    r"two|three|1\.5|one and a half)( (of )?(it|that|portion|a portion|the portion|plate|serving|"
                    r"servings|times|as much))?( please)?$|^(double|halve) it$")
_SLOT_FIX = re.compile(r"^(no,? |actually,? |sorry,? )*(it was|make it|change it to|that was|it'?s)? ?"
                       r"(?P<slot>breakfast|lunch|snack|dinner)(,? not (breakfast|lunch|snack|dinner))?( please)?$")
FACTORS = {"half": 0.5, "quarter": 0.25, "double": 2.0, "twice": 2.0, "two": 2.0, "three": 3.0, "1.5": 1.5,
           "one and a half": 1.5, "halve": 0.5}

YES = {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm", "do it", "go ahead", "correct", "right",
       "haan", "han", "ha", "ji", "haan ji", "theek hai", "हाँ", "हां", "जी", "हाँ जी", "ठीक है",
       "ஆம்", "ஆமா", "சரி", "ಹೌದು", "ಸರಿ", "అవును", "సరే"}
NO = {"no", "nope", "nah", "cancel", "don't", "do not", "stop", "never mind", "nahi", "nahin", "na",
      "नहीं", "ना", "இல்லை", "வேண்டாம்", "ಇಲ್ಲ", "ಬೇಡ", "కాదు", "వద్దు"}


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[.!?।,]+$", "", (t or "").strip().lower())).strip()


def yes_no(*texts: str | None) -> str | None:
    """'yes' | 'no' | None for short confirmations in English, Hindi, Tamil, Kannada, Telugu."""
    for t in texts:
        n = _norm(t or "")
        n2 = re.sub(r"^(yes|no)[, ]+(please|it|that)$", r"\1", n)
        for cand in (n, n2, re.sub(r"[, ]*(please|thanks|thank you)$", "", n)):
            if cand in YES or re.fullmatch(r"(yes|yeah|ok|okay|sure)[, ]+(do it|go ahead|confirm|delete it|please)", cand):
                return "yes"
            if cand in NO or re.fullmatch(r"(no|nope)[, ]+(don'?t|cancel|stop|thanks)", cand):
                return "no"
    return None


def _rank(word: str | None, items: list[dict]) -> int | None:
    if not word:
        return None
    if word == "last":
        return len(items) or None
    if word.isdigit():
        return int(word)
    return ORDINALS.get(word)


def _item(working: dict, rank: int | None) -> dict | None:
    reco = working.get("last_reco") or {}
    items = reco.get("items") or []
    if not rank or rank < 1 or rank > len(items):
        return None
    it = items[rank - 1]
    return {**it, "session_id": reco.get("session_id")} if it.get("reco_item_id") and reco.get("session_id") else None


def scale_portion(portion: str | None, factor: float) -> str:
    """'2 piece' ×0.5 → '1 piece'; '150 g' → '75 g'; None → '0.5 serving'; 'half bowl' → '0.25 bowl'."""
    words = {"half": 0.5, "quarter": 0.25, "one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "double": 2}
    if portion:
        m = re.match(r"^\s*(\d+/\d+|\d+(?:\.\d+)?|[a-z]+)\s+(.+)$", portion.strip().lower())
        if m:
            q = m.group(1)
            if "/" in q:
                a, b = q.split("/")
                qv = float(a) / float(b)
            elif re.fullmatch(r"\d+(?:\.\d+)?", q):
                qv = float(q)
            else:
                qv = words.get(q)
            if qv is not None:
                return f"{round(qv * factor, 2):g} {m.group(2)}"
    return f"{factor:g} serving"


def scaled_text(parts: list[dict], factor: float) -> str:
    return ", ".join(f"{scale_portion(p.get('portion'), factor)} {p['dish']}" for p in parts if p.get("dish"))


DraftLoader = Callable[[str], dict | None]       # draft_id → {"parts": [...], "slot", "local_date", "text"} | None


def resolve(text: str, working: dict | None, load_draft: DraftLoader | None = None) -> tuple[Route, dict] | None:
    """(Route, extras) where extras may carry {"highlight": reco_item_id}."""
    working = working or {}
    t = _norm(text)
    if not t:
        return None
    m = _PICK.match(t)
    if m and (working.get("last_reco") or {}).get("items"):
        word = m.group(7) or m.group(10)
        it = _item(working, _rank(word, working["last_reco"]["items"]))
        if it:
            return (Route("choose_dish", 0.95, "referent", "choose_dish",
                          {"session_id": it["session_id"], "reco_item_id": it["reco_item_id"]}, True,
                          hints={"title": it.get("title"), "referent": f"rank {it.get('rank')}",
                                 "working_patch": {"last_choice": {"title": it.get("title"),
                                                                   "reco_item_id": it["reco_item_id"],
                                                                   "session_id": it["session_id"]}}}),
                    {"highlight": it["reco_item_id"]})
    m = _LOG_IT.match(t)
    if m:
        target = None
        if m.groupdict().get("ord"):
            it = _item(working, _rank(m.group("ord"), (working.get("last_reco") or {}).get("items") or []))
            target = it and it.get("title")
        else:
            target = (working.get("last_choice") or {}).get("title")
        if target:
            args: dict[str, Any] = {"text": _combo_text(target)}
            if m.groupdict().get("slot"):
                args["slot"] = m.group("slot")
            return Route("draft_log", 0.93, "referent", "draft_log", args, True,
                         hints={"referent": "log_it", "title": target}), {}
    draft_id = working.get("open_draft_id")
    if draft_id and load_draft is not None:
        m = _SCALE.match(t)
        if m:
            word = m.group("f") or ("half" if "halve" in t else "double")
            d = load_draft(draft_id)
            if d and d.get("parts"):
                args = {"text": scaled_text(d["parts"], FACTORS.get(word, 1.0)), "slot": d.get("slot")}
                if d.get("local_date"):
                    args["local_date"] = d["local_date"]
                return Route("draft_log", 0.93, "referent", "draft_log", {k: v for k, v in args.items() if v}, True,
                             hints={"referent": f"scale x{FACTORS.get(word, 1.0):g}", "replaces_draft": draft_id}), {}
        m = _SLOT_FIX.match(t)
        if m and m.group("slot") in SLOTS:
            d = load_draft(draft_id)
            if d and d.get("text"):
                args = {"text": d["text"], "slot": m.group("slot")}
                if d.get("local_date"):
                    args["local_date"] = d["local_date"]
                return Route("draft_log", 0.93, "referent", "draft_log", args, True,
                             hints={"referent": f"slot={m.group('slot')}", "replaces_draft": draft_id}), {}
    return None


def _combo_text(title: str) -> str:
    """'Dal tadka + Jeera rice + Kachumber salad' → 'Dal tadka, Jeera rice, Kachumber salad' (one line per part)."""
    return ", ".join(p.strip() for p in re.split(r"\s*\+\s*", title) if p.strip())
