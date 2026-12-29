"""`log_draft` task: text -> parsed parts -> resolved items (LogDraftCard). draft_id = task id.

Deterministic parser for typed/spoken lists ("2 chapati, dal and a bowl of rice"). B4's assistant turns
will pass structured items instead; the resolve step is shared.
"""
from __future__ import annotations

import re
from datetime import date

from app.actions.handlers.common import item_from_resolution, resolver, user_region_key
from app.domain.contracts import EventType
from app.services import intake_v3 as intake
from app.services.nutrition.portions import _NUM_WORDS, _UNIT_ALIASES
from app.tasks.runner import PermanentStepError, StepDef, TaskDef, register_task

_SPLIT = re.compile(r"\s*(?:,|;|\+|&|\band\b|\bwith\b|\bplus\b)\s*", re.I)
_QTY = r"(?:\d+/\d+|\d+(?:\.\d+)?|" + "|".join(sorted(_NUM_WORDS, key=len, reverse=True)) + r")"
_LEAD = re.compile(rf"^(?P<q>{_QTY})\s*(?P<u>[a-z]+)?\s+(?:of\s+)?(?P<rest>.+)$", re.I)
_TRAIL_G = re.compile(r"^(?P<rest>.+?)\s+(?P<q>\d+(?:\.\d+)?)\s*(?P<u>g|gm|gms|grams|ml)$", re.I)
MAX_PARTS = 12
# B7: spoken/typed logs arrive as whole sentences ("I had 2 chapati and dal for dinner"); the B4 router passes
# them through, so the lead-in and the time phrase are removed before splitting (slot comes from the router).
_LEAD_IN = re.compile(r"^(?:(?:ok(?:ay)?|so|well|um+),?\s+)?(?:i\s+(?:just\s+|also\s+)?(?:had|ate|drank|have had|'ve had)"
                      r"|i've\s+(?:had|eaten)|please\s+log|log|add|record)\s+", re.I)
_TIME_TAIL = re.compile(r"\s+(?:(?:for|at)\s+(?:breakfast|lunch|snack|dinner)(?:\s+(?:today|yesterday))?"
                        r"|today|tonight|this morning|just now|now)\s*[.!?]*$", re.I)


def parse_parts(text: str) -> list[dict]:
    """'2 chapati, a bowl of dal and rice 150g' ->
       [{dish: chapati, portion: '2 piece'}, {dish: dal, portion: '1 bowl'}, {dish: rice, portion: '150 g'}]"""
    parts = []
    text = _TIME_TAIL.sub("", _LEAD_IN.sub("", text.strip()))
    for raw in _SPLIT.split(text):
        s = re.sub(r"\s+", " ", raw).strip(" .!?")
        if not s:
            continue
        dish, portion = s, None
        m = _TRAIL_G.match(s)
        if m:
            dish, portion = m["rest"], f"{m['q']} {m['u']}"
        else:
            m = _LEAD.match(s)
            if m:
                q, u, rest = m["q"].lower(), (m["u"] or "").lower(), m["rest"]
                if u and u in _UNIT_ALIASES:
                    dish, portion = rest, f"{q} {u}"
                else:                                     # "2 chapati" -> count of pieces
                    dish = f"{u} {rest}".strip() if u else rest
                    portion = None if q in ("a", "an", "one") else f"{q} piece"
        dish = dish.strip()
        if dish:
            parts.append({"dish": dish, "portion": portion})
    return parts[:MAX_PARTS]


def _parse(ctx) -> dict:
    inp = ctx.input
    parts = parse_parts(inp["text"])
    if not parts:
        raise PermanentStepError("nothing_to_log", "I couldn't find any food in that.")
    now = intake.user_now(ctx.conn, ctx.user_id)
    return {"parts": parts, "slot": inp.get("slot") or intake.default_slot(now),
            "local_date": inp.get("local_date") or now.date().isoformat()}


def _resolve(ctx) -> dict:
    p = ctx.outputs["parse"]
    region = user_region_key(ctx.conn, ctx.user_id)
    r = resolver(ctx, ctx.conn)
    items = [item_from_resolution(x["dish"], r.resolve(x["dish"], x["portion"], None, region)) for x in p["parts"]]
    card = {"card": "log_draft", "draft_id": str(ctx.task_id), "slot": p["slot"], "local_date": p["local_date"],
            "items": items}
    ctx.emit(EventType.card, {"card": card})
    return {"card": card}


register_task(TaskDef(
    kind="log_draft",
    steps=lambda inp: [StepDef("parse", _parse, key=lambda i: {k: i.get(k) for k in ("text", "slot", "local_date")}),
                       StepDef("resolve", _resolve, key=lambda i: None)],
    finish=lambda inp, out: {"card": out["resolve"]["card"]},
    max_attempts=3,
))
