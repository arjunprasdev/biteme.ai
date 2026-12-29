"""Semantic memory (B8): stated facts → typed fact keys, and the per-agent read views of v3.1 §2.5.

Parsing is deterministic (no model): a stated fact becomes one or more `user_memory` rows
  allergy:<item>   "I'm allergic to peanuts"            → hard filter (allergies)
  dislike:<item>   "I don't eat mushrooms", "I hate okra" → hard filter (avoided)
  like:<item>      "I love dosa"                         → soft ranking evidence (context_fit)
  diet:pref        "I'm vegan"                           → overrides profile diet for recommendations
  routine:<slot>   "I eat dinner late"                   → shown + given to the orchestrator; no ranking effect
  note:<hash>      anything else                         → shown + given to the orchestrator only
Inferred facts come only from the deterministic habit builder (personal.context_prefs), never from a model.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.db.repos.memory import MemoryRepo
from app.services.nutrition.text import norm

DIETS = {"vegetarian": "veg", "veg": "veg", "vegan": "vegan", "jain": "jain", "eggetarian": "eggetarian",
         "non vegetarian": "nonveg", "non veg": "nonveg", "nonveg": "nonveg"}
_LEAD = r"^(?:please\s+)?(?:remember(?:\s+that)?\s+|note(?:\s+that)?\s+)?"
_RX = [
    ("allergy", re.compile(_LEAD + r"(?:i\s*(?:'m|am)\s+)?allergic\s+to\s+(?P<x>.+)$")),
    ("allergy", re.compile(_LEAD + r"i\s+have\s+an?\s+(?P<x>.+?)\s+allergy$")),
    ("diet", re.compile(_LEAD + r"i\s*(?:'m|am)\s+(?:a\s+|strictly\s+|now\s+)?(?P<x>vegetarian|vegan|jain|eggetarian|"
                                r"non[\s-]?veg(?:etarian)?)$")),
    ("diet_meat", re.compile(_LEAD + r"i\s+(?:do\s*n[o']?t|don'?t|never)\s+eat\s+(?:meat|non[\s-]?veg)$")),
    ("dislike", re.compile(_LEAD + r"i\s+(?:do\s+not|don'?t|never|can'?t|cannot|won'?t)\s+(?:eat|like|have|stand|want)\s+"
                                   r"(?P<x>.+)$")),
    ("dislike", re.compile(_LEAD + r"i\s+(?:hate|dislike|avoid)\s+(?P<x>.+)$")),
    ("dislike", re.compile(_LEAD + r"no\s+(?P<x>.+?)\s+(?:for\s+me|please)$")),
    ("like", re.compile(_LEAD + r"i\s+(?:really\s+)?(?:love|like|enjoy|prefer)\s+(?P<x>.+)$")),
    ("routine", re.compile(_LEAD + r"i\s+(?:usually\s+|always\s+|often\s+)?(?:eat|have)\s+(?P<slot>breakfast|lunch|dinner)"
                                   r"\s+(?P<x>late|early|at\s+.+|around\s+.+)$")),
]
_SPLIT = re.compile(r"\s*(?:,|\band\b|\bor\b|&)\s*")
_STRIP = re.compile(r"^(?:any|anything\s+with|eating|the|a|an)\s+|\s+(?:at\s+all|anymore|any\s+more|please)$")


@dataclass
class ParsedFact:
    fact_key: str
    text: str
    value: dict[str, Any] = field(default_factory=dict)


def _singular(w: str) -> str:
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith(("oes", "ches", "shes")):
        return w[:-2]
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        return w[:-1]
    return w


def _items(x: str) -> list[str]:
    out = []
    for part in _SPLIT.split(x):
        p = part.strip()
        for _ in range(3):
            p = _STRIP.sub("", p).strip()
        if p:
            out.append(p)
    return out


def parse_fact(text: str) -> list[ParsedFact]:
    raw = " ".join(text.strip().rstrip(".!").split())
    t = re.sub(r"[.!?]+$", "", raw.lower()).strip()
    for kind, rx in _RX:
        m = rx.match(t)
        if not m:
            continue
        if kind == "diet":
            d = DIETS.get(norm(m.group("x")).replace("-", " "), DIETS.get(norm(m.group("x"))))
            if d:
                return [ParsedFact("diet:pref", raw, {"diet": d})]
            continue
        if kind == "diet_meat":
            return [ParsedFact("diet:pref", raw, {"diet": "veg"})]
        if kind == "routine":
            slot = m.group("slot")
            return [ParsedFact(f"routine:{slot}", raw, {"slot": slot, "when": m.group("x")})]
        items = _items(m.group("x"))
        if not items:
            break
        out = []
        for it in items:
            n = norm(it)
            words = sorted({n, _singular(n)})
            label = {"allergy": f"Allergic to {it}", "dislike": f"Doesn't eat {it}", "like": f"Likes {it}"}[kind]
            out.append(ParsedFact(f"{kind}:{_singular(n)}", label if len(items) > 1 else raw,
                                  {"type": kind, "item": _singular(n), "words": words}))
        return out
    return [ParsedFact("note:" + hashlib.sha1(norm(raw).encode()).hexdigest()[:10], raw, {"type": "note"})]


# ---------------------------------------------------------------- effects on recommendations
@dataclass
class MemoryEffects:
    allergies: list[str] = field(default_factory=list)
    avoided: list[str] = field(default_factory=list)
    likes: list[dict] = field(default_factory=list)       # [{item, words, text}]
    diet: str | None = None
    version: str = ""


def effects(conn, user_id: UUID) -> MemoryEffects:
    """Active STATED facts that change ranking/filters (verifier view: hard constraints)."""
    rows = conn.execute(
        """select id, fact_key, value, text, updated_at from public.user_memory
            where user_id = %s and status = 'active' and kind = 'stated' order by updated_at""", (user_id,)).fetchall()
    e = MemoryEffects()
    for r in rows:
        k, v = r["fact_key"], r["value"] or {}
        if k.startswith("allergy:"):
            e.allergies.append(v.get("item") or k.split(":", 1)[1])
        elif k.startswith("dislike:"):
            e.avoided.extend(v.get("words") or [k.split(":", 1)[1]])
        elif k.startswith("like:"):
            e.likes.append({"item": v.get("item"), "words": v.get("words") or [v.get("item")], "text": r["text"]})
        elif k == "diet:pref" and v.get("diet"):
            e.diet = v["diet"]
    e.version = memory_version(conn, user_id)
    return e


def memory_version(conn, user_id: UUID) -> str:
    r = conn.execute("""select count(*) as n, max(updated_at) as t from public.user_memory
                         where user_id = %s and status in ('active','rejected')""", (user_id,)).fetchone()
    return f"{r['n']}:{r['t'].isoformat() if r['t'] else '-'}"


# ---------------------------------------------------------------- read views (v3.1 §2.5)
def orchestrator_view(conn, user_id: UUID, limit: int = 20) -> list[str]:
    """Working memory is loaded separately; this is the semantic summary: every active stated fact, then
    active inferred patterns (labelled). Rejected and deleted facts are never shown to the model."""
    rows = MemoryRepo(conn).list_facts(user_id)
    stated = [r["text"] for r in rows if r["kind"] == "stated"]
    inferred = [f"(pattern) {r['text']}" for r in rows if r["kind"] == "inferred" and float(r["confidence"]) >= 0.6]
    return (stated + inferred)[:limit]


def verifier_view(conn, user_id: UUID) -> dict[str, Any]:
    """The user's hard constraints: profile diet/allergies/avoided merged with stated facts."""
    p = conn.execute("select diet_pref, allergies, avoided_foods from public.profiles where user_id = %s",
                     (user_id,)).fetchone() or {}
    e = effects(conn, user_id)
    return {"diet": e.diet or p.get("diet_pref") or "veg",
            "allergies": sorted(set(list(p.get("allergies") or []) + e.allergies)),
            "avoided": sorted(set(list(p.get("avoided_foods") or []) + e.avoided))}


def nutrition_agent_view() -> dict:
    """The hosted Nutrition agent gets NO personal data (B6 job = {dish, portion, region_key} only)."""
    return {}
