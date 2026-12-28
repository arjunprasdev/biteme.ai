"""Deterministic nutrition computation (ARCHITECTURE-v3.1 §3.4). Code computes every number:

    nutrient = Σ grams_raw × per_100g / 100 × retention          (whole recipe)
    portion  = recipe × portion_g / cooked_weight                  (cooked_weight = recorded, else raw × yield)
             | recipe / servings                                   (no portion grams)

Each ingredient's composition comes from the highest-precedence source that has it (SOURCE_PRECEDENCE, §3.2).
Coverage is the share of non-water grams with a composition; missing grams can only add nutrients, so the high end
of the range is widened by 1/coverage. Water is known to contribute nothing."""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from app.domain.models import NUTRIENTS, NutritionFacts, Provenance, SourceRef
from app.services.nutrition.rules import NutritionRules

# IFCT (when licensed) > INDB ingredient layer > USDA Foundation > SR Legacy > INDB's US and UK gap-fill sheets.
SOURCE_PRECEDENCE = ("ifct", "indb", "usda_foundation", "usda_sr_legacy", "usda_fndds", "indb_us_fct", "indb_uk_fct")
# Only sodium among the core nutrients has a USDA retention factor (USDA_nrf: minerals and vitamins).
RETENTION_NUTRIENTS = {"sodium_mg": "sodium"}
WATER = re.compile(r"^\s*water\b", re.I)
BASE_UNCERTAINTY = {"indb": 0.10, "usda": 0.10, "declared": 0.05, "web_published": 0.10, "derived": 0.15,
                    "user": 0.15, "demo": 0.25, "estimate": 0.35}


@dataclass(frozen=True)
class Line:
    ingredient_id: int | None
    grams: float
    name: str = ""


@dataclass(frozen=True)
class Composition:
    ingredient_id: int
    dataset: str
    per_100g: dict
    retention_profile: str | None = None
    source_id: int | None = None


def pick_compositions(rows: Iterable[dict]) -> dict[int, Composition]:
    """One composition per ingredient, by SOURCE_PRECEDENCE (rows: FoodGraphRepo.ingredient_nutrients)."""
    rank = {code: i for i, code in enumerate(SOURCE_PRECEDENCE)}
    best: dict[int, Composition] = {}
    for r in rows:
        if not r.get("per_100g") or r["per_100g"].get("kcal") is None:
            continue
        comp = Composition(r["ingredient_id"], r.get("source_code_dataset") or "", r["per_100g"],
                           r.get("retention_profile"), r.get("source_id"))
        cur = best.get(comp.ingredient_id)
        if cur is None or rank.get(comp.dataset, 99) < rank.get(cur.dataset, 99):
            best[comp.ingredient_id] = comp
    return best


@dataclass
class Totals:
    values: dict[str, float]
    raw_g: float
    nonwater_g: float
    covered_g: float
    datasets: set[str]
    missing: list[str]

    @property
    def coverage(self) -> float:
        return round(self.covered_g / self.nonwater_g, 3) if self.nonwater_g > 0 else 1.0


def recipe_totals(lines: Iterable[Line], comps: dict[int, Composition], rules: NutritionRules | None = None) -> Totals:
    values = {k: 0.0 for k in NUTRIENTS}
    raw = nonwater = covered = 0.0
    datasets: set[str] = set()
    missing: list[str] = []
    for line in lines:
        grams = max(float(line.grams or 0), 0.0)
        raw += grams
        if WATER.match(line.name or ""):
            continue
        nonwater += grams
        comp = comps.get(line.ingredient_id) if line.ingredient_id is not None else None
        if comp is None:
            missing.append(line.name or str(line.ingredient_id))
            continue
        covered += grams
        datasets.add(comp.dataset)
        for key in NUTRIENTS:
            per_100 = comp.per_100g.get(key)
            if per_100 is None:
                continue
            amount = grams * float(per_100) / 100
            if key in RETENTION_NUTRIENTS and rules is not None:
                pct = rules.retention_pct(comp.retention_profile, RETENTION_NUTRIENTS[key])
                if pct is not None:
                    amount *= pct / 100
            values[key] += amount
    return Totals(values, raw, nonwater, covered, datasets, missing)


def facts(values: dict[str, float], *, provenance: Provenance, sources: list[SourceRef], uncertainty: float,
          coverage: float = 1.0, point: bool = False, status: str = "final") -> NutritionFacts:
    """Wrap computed values with range and confidence. `point` = published panel (no range)."""
    rounded = {k: round(float(values.get(k) or 0), 1) for k in NUTRIENTS}
    rng = None
    if not point:
        widen = 1 / max(coverage, 0.25)
        rng = {k: (round(v * (1 - uncertainty), 1), round(v * (1 + uncertainty) * widen, 1)) for k, v in rounded.items()}
    confidence = round(max(0.2, min(0.95, (1 - uncertainty - 0.05) * coverage)), 2)
    return NutritionFacts(**rounded, range=rng, provenance=provenance, sources=sources, confidence=confidence,
                          status=status)


def recipe_facts(lines: list[Line], comps: dict[int, Composition], *, provenance: Provenance,
                 sources: list[SourceRef], rules: NutritionRules | None = None, servings: float = 1,
                 portion_g: float | None = None, cooked_weight_g: float | None = None, yield_factor: float = 1.0,
                 uncertainty: float | None = None) -> tuple[NutritionFacts, Totals]:
    """Nutrition for one portion of a recipe: `portion_g` of the cooked dish, else 1/servings of it."""
    totals = recipe_totals(lines, comps, rules)
    if portion_g is not None:
        cooked = cooked_weight_g or totals.raw_g * yield_factor
        fraction = portion_g / cooked if cooked > 0 else 0.0
    else:
        fraction = 1 / max(servings, 1e-9)
    u = uncertainty if uncertainty is not None else BASE_UNCERTAINTY.get(provenance, 0.15)
    values = {k: v * fraction for k, v in totals.values.items()}
    return facts(values, provenance=provenance, sources=sources, uncertainty=u, coverage=totals.coverage), totals


def food_values(food: dict, grams: float | None = None) -> dict[str, float]:
    """A published dish row (foods): per serving, or per `grams` from per-100 g (falling back to per serving)."""
    serving_g = float(food["serving_g"]) if food.get("serving_g") else None
    out: dict[str, float] = {}
    for key, col in zip(NUTRIENTS, ("kcal", "protein", "carbs", "fat", "fibre", "sugar", "sodium", "sfa")):
        per_100, per_serving = food.get(f"{col}_100"), food.get(f"{col}_serving")
        if grams is None:
            if per_serving is not None:
                v = float(per_serving)
            elif per_100 is not None and serving_g:
                v = float(per_100) * serving_g / 100
            else:
                v = 0.0
        elif per_100 is not None:
            v = float(per_100) * grams / 100
        elif per_serving is not None and serving_g:
            v = float(per_serving) * grams / serving_g
        else:
            v = 0.0
        out[key] = v
    return out


def per_100g_values(per_100g: dict[str, Any], grams: float) -> dict[str, float]:
    return {k: float(per_100g.get(k) or 0) * grams / 100 for k in NUTRIENTS}


def scaled(values: dict[str, float], factor: float) -> dict[str, float]:
    return {k: v * factor for k, v in values.items()}


async def compute(repos: Any, lines: list[Line], *, rules: NutritionRules, provenance: Provenance = "derived",
                  sources: list[SourceRef] | None = None, servings: float = 1, portion_g: float | None = None,
                  cooked_weight_g: float | None = None, family: str = "other") -> tuple[NutritionFacts, Totals]:
    """nutrition_service.compute: load compositions for the lines and compute one portion (used by the resolver,
    the accuracy harness and, from B6, the Nutrition agent's compute_nutrition tool)."""
    ids = sorted({line.ingredient_id for line in lines if line.ingredient_id is not None})
    comps = pick_compositions(await repos.food_graph.ingredient_nutrients(ids))
    return recipe_facts(lines, comps, provenance=provenance, sources=sources or [], rules=rules, servings=servings,
                        portion_g=portion_g, cooked_weight_g=cooked_weight_g, yield_factor=rules.yield_factor(family))
