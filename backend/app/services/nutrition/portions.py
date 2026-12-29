"""Portion text → grams, deterministic. '200 g', '1.5 cups', '2 rotis', 'half plate', '' (= one serving)."""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.services.nutrition.rules import family_value

_NUM_WORDS = {"half": 0.5, "quarter": 0.25, "one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4,
              "five": 5, "six": 6, "double": 2, "single": 1}
_UNIT_ALIASES = {
    "g": "g", "gm": "g", "gms": "g", "gram": "g", "grams": "g", "kg": "kg", "ml": "ml", "l": "l", "litre": "l", "liter": "l",
    "plate": "plate", "plates": "plate", "bowl": "bowl", "bowls": "bowl", "katori": "katori", "katoris": "katori",
    "cup": "cup", "cups": "cup", "glass": "glass", "glasses": "glass", "mug": "mug", "bottle": "bottle",
    "piece": "piece", "pieces": "piece", "pc": "piece", "pcs": "piece", "nos": "piece", "no": "piece",
    "slice": "slice", "slices": "slice", "scoop": "scoop", "scoops": "scoop", "handful": "handful",
    "serving": "serving", "servings": "serving", "portion": "serving", "portions": "serving",
}
_RX = re.compile(r"^\s*(?P<q>\d+/\d+|\d+(?:\.\d+)?|[a-z]+)?\s*(?P<u>[a-z]+)?")


@dataclass(frozen=True)
class Portion:
    grams: float
    quantity: float
    unit: str            # canonical unit ('serving' when unknown)
    label: str           # human label, e.g. "1 bowl (150 g)"
    assumed: bool        # True when grams came from a family standard, not the user


def _qty(tok: str | None) -> float | None:
    if tok is None:
        return None
    if "/" in tok:
        a, b = tok.split("/")
        return float(a) / float(b) if float(b) else None
    try:
        return float(tok)
    except ValueError:
        return _NUM_WORDS.get(tok)


def parse_portion(text: str | None, *, family: str | None, rules: dict,
                  serving_g: float | None = None, serving_desc: str | None = None) -> Portion:
    """serving_g/serving_desc = the reference's own serving (INDB/FNDDS) — preferred for 'serving'."""
    std = family_value(rules["portion_standards"], family)
    default = dict(rules["portion_standards"]["_default"])
    t = re.sub(r"[^a-z0-9./ ]+", " ", (text or "").lower()).strip()   # keep decimals and fractions
    t = re.sub(r"(\d)\s*(g|kg|ml|l)\b", r"\1 \2", t)                   # '200g' → '200 g'
    q, u = 1.0, "serving"
    if t:
        m = _RX.match(t)
        qq, uu = _qty(m.group("q")), m.group("u")
        if qq is None and m.group("q") in _UNIT_ALIASES:          # "bowl of dal"
            uu, qq = m.group("q"), 1.0
        q = qq if qq is not None else 1.0
        if uu:
            u = _UNIT_ALIASES.get(uu, "piece")                    # '2 rotis' → piece
    if u in ("g", "ml"):
        return Portion(q, q, u, f"{q:g} {u}", False)
    if u in ("kg", "l"):
        return Portion(q * 1000, q, u, f"{q:g} {u}", False)
    if u == "serving" and serving_g:
        g = q * float(serving_g)
        return Portion(g, q, u, f"{q:g} × {serving_desc or 'serving'} ({g:.0f} g)", False)
    per = std.get(u) or default.get(u) or std.get("serving") or default["serving"]
    g = q * float(per)
    return Portion(g, q, u, f"{q:g} {u} (~{g:.0f} g)", True)
