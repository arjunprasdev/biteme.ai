"""Deterministic role/family/cuisine for a dish name (data/rules/classification_v1.json)."""
from __future__ import annotations

from dataclasses import dataclass

from app.services.nutrition.rules import classification
from app.services.nutrition.text import has_phrase, norm


@dataclass(frozen=True)
class DishClass:
    family: str | None
    role: str
    cuisine: str | None
    rule_keyword: str | None = None


def classify(name: str, category: str | None = None) -> DishClass:
    """First rule whose keyword occurs as a whole phrase wins. Longer keywords are tried first within a
    rule so 'teriyaki noodles' beats 'noodles' for the explanation, but rule ORDER decides the family
    (e.g. 'chicken biryani' → biryani because biryani precedes chicken_dish)."""
    cfg = classification()
    n = norm(f"{name} {category or ''}")
    for r in cfg["rules"]:
        for kw in sorted(r["keywords"], key=len, reverse=True):
            if has_phrase(n, kw):
                return DishClass(r["family"], r["role"], r["cuisine"], kw)
    d = cfg["default"]
    return DishClass(d["family"], d["role"], d["cuisine"], None)
