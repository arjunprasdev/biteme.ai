"""Deterministic nutrition arithmetic. No model ever produces these numbers.

Per-portion totals = Σ grams_raw × per_100g/100 × retention, scaled to portion/serving.
per-100 g (as served) additionally needs cooked weight = cooked_weight_g or raw × yield factor."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping

from app.services.nutrition.rules import NUTRIENTS

# Ingredient-source precedence (ARCHITECTURE §3.2). Lower = preferred.
# IFCT (if licensed) > INDB ingredient layer > USDA Foundation > SR Legacy > (INDB's US sheet) > UK.
SOURCE_PRECEDENCE = ("ifct", "indb", "usda_foundation", "usda_sr_legacy", "indb_us_fct", "indb_uk_fct",
                     "usda_fndds", "usda_branded")


def precedence(code: str | None) -> int:
    try:
        return SOURCE_PRECEDENCE.index(code or "")
    except ValueError:
        return len(SOURCE_PRECEDENCE)


@dataclass
class Line:
    ingredient_id: int | None
    name: str
    grams_raw: float
    per_100g: Mapping[str, float | None] | None          # chosen source (None = unmapped)
    source_code: str | None = None
    alternatives: list[Mapping[str, float | None]] = field(default_factory=list)   # other sources, for range
    mapping_confidence: float = 1.0
    retention: Mapping[str, float] | None = None          # nutrient key → factor (0..1)


@dataclass
class Computed:
    totals: dict[str, float | None]          # whole recipe
    lo: dict[str, float | None]
    hi: dict[str, float | None]
    raw_weight_g: float
    mapped_weight_g: float
    unmapped: list[str]
    sources: list[str]

    @property
    def coverage(self) -> float:
        return self.mapped_weight_g / self.raw_weight_g if self.raw_weight_g else 0.0


def choose_source(rows: Iterable[Mapping]) -> tuple[Mapping | None, list[Mapping]]:
    """rows: [{'per_100g': {...}, 'source_code': 'indb'|...}] → (chosen per_100g row, alternatives)."""
    rows = sorted(rows, key=lambda r: precedence(r.get("source_code")))
    return (rows[0], rows[1:]) if rows else (None, [])


def compute_lines(lines: list[Line]) -> Computed:
    tot = {k: 0.0 for k in NUTRIENTS}
    lo, hi = dict(tot), dict(tot)
    seen = {k: False for k in NUTRIENTS}
    raw = mapped = 0.0
    unmapped, sources = [], set()
    for ln in lines:
        g = max(0.0, float(ln.grams_raw or 0))
        raw += g
        if not ln.per_100g:
            unmapped.append(ln.name)
            continue
        mapped += g
        if ln.source_code:
            sources.add(ln.source_code)
        for k in NUTRIENTS:
            v = ln.per_100g.get(k)
            if v is None:
                continue
            ret = (ln.retention or {}).get(k, 1.0)
            val = g * float(v) / 100 * ret
            alts = [g * float(a[k]) / 100 * ret for a in ln.alternatives if a.get(k) is not None]
            # mapping doubt widens the band symmetrically
            doubt = val * (1 - max(0.0, min(1.0, ln.mapping_confidence)))
            tot[k] += val
            lo[k] += min([val - doubt, *alts])
            hi[k] += max([val + doubt, *alts])
            seen[k] = True
    nz = lambda d: {k: (round(d[k], 2) if seen[k] else None) for k in NUTRIENTS}
    return Computed(nz(tot), nz(lo), nz(hi), raw, mapped, unmapped, sorted(sources))


def scale(values: Mapping[str, float | None], factor: float) -> dict[str, float | None]:
    return {k: (round(float(v) * factor, 2) if v is not None else None) for k, v in values.items()}


def per_portion(c: Computed, *, portion_g: float | None, servings: float, cooked_weight_g: float | None,
                yield_factor: float) -> tuple[dict, dict, dict, float]:
    """Returns (point, lo, hi, factor). With a gram portion we need the cooked weight; otherwise
    one portion = recipe / servings."""
    cooked = cooked_weight_g or (c.raw_weight_g * yield_factor)
    if portion_g and cooked:
        f = portion_g / cooked
    else:
        f = 1.0 / (servings or 1.0)
    return scale(c.totals, f), scale(c.lo, f), scale(c.hi, f), f


def band(point: Mapping[str, float | None], rel: float) -> tuple[dict, dict]:
    """± rel around a point (used when a source publishes only point values)."""
    return ({k: (round(v * (1 - rel), 2) if v is not None else None) for k, v in point.items()},
            {k: (round(v * (1 + rel), 2) if v is not None else None) for k, v in point.items()})


def kcal_density_ok(kcal: float | None, grams: float | None, bounds: list[float]) -> bool | None:
    if not kcal or not grams:
        return None
    d = kcal / grams * 100
    return bounds[0] <= d <= bounds[2]


def atwater_kcal(p: float | None, c: float | None, f: float | None) -> float | None:
    if None in (p, c, f):
        return None
    return 4 * p + 4 * c + 9 * f
