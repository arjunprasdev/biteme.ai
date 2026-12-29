"""Combine component Nutrition objects into one combo Nutrition — code computes every number.

* Nutrient sums: a nutrient is summed only if EVERY component knows it (unknown ≠ 0) — else None.
* kcal range: sum of component ranges (a component without a range contributes its point value).
* Provenance: the least-trusted component's provenance (a combo is only as sourced as its weakest part).
* Sources: union (deduplicated). Confidence: minimum. Status: provisional if any component is.
"""
from __future__ import annotations

from app.domain.contracts import Nutrition

NUTRIENTS = ("kcal", "protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g", "sodium_mg", "sfa_g")
TRUST = ["declared", "indb", "usda", "web_published", "derived", "user", "demo", "estimate"]   # high → low


def _prov(n: Nutrition) -> str:
    return n.provenance if isinstance(n.provenance, str) else n.provenance.value


def combine(parts: list[Nutrition], portion: str | None = None) -> Nutrition:
    if not parts:
        raise ValueError("no components")
    point: dict[str, float | None] = {}
    for k in NUTRIENTS:
        vals = [getattr(p, k) for p in parts]
        point[k] = round(sum(vals), 1) if all(v is not None for v in vals) else None
    rng: dict[str, tuple[float, float]] = {}
    for k in NUTRIENTS:
        if point[k] is None:
            continue
        if any(p.range and k in p.range for p in parts):
            lo = sum((p.range[k][0] if p.range and k in p.range else getattr(p, k)) for p in parts)
            hi = sum((p.range[k][1] if p.range and k in p.range else getattr(p, k)) for p in parts)
            rng[k] = (round(lo, 1), round(hi, 1))
    prov = max((_prov(p) for p in parts), key=lambda x: TRUST.index(x) if x in TRUST else len(TRUST))
    seen, sources = set(), []
    for p in parts:
        for s in p.sources:
            key = (s.title, s.url)
            if key not in seen:
                seen.add(key)
                sources.append(s)
    status = "provisional" if any((p.status if isinstance(p.status, str) else p.status.value) == "provisional"
                                  for p in parts) else "final"
    return Nutrition(**point, range=rng or None, provenance=prov, sources=sources,
                     confidence=round(min(p.confidence for p in parts), 2), status=status, portion=portion)


def scale(n: Nutrition, f: float, portion: str | None = None) -> Nutrition:
    """Portion scaling for make_it_fit (e.g. half portion). Numbers scale linearly."""
    d = n.model_dump()
    for k in NUTRIENTS:
        if d.get(k) is not None:
            d[k] = round(d[k] * f, 1)
    if n.range:
        d["range"] = {k: (round(lo * f, 1), round(hi * f, 1)) for k, (lo, hi) in n.range.items()}
    d["portion"] = portion or d.get("portion")
    d["resolution_id"] = None
    return Nutrition.model_validate(d)
