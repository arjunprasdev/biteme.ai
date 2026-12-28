"""Nutrition rules (nutrition_rules table, migration 007): portion standards, yield factors, combo rules, density
bounds, dish-class priors and retention factors. Active DB versions override the bundled defaults in
backend/data/nutrition_rules_v1.json; class priors and density bounds exist only once scripts.seed_nutrition_rules
has derived them from the dish data (no hand-set nutrient values)."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULTS_PATH = Path(__file__).resolve().parents[3] / "data" / "nutrition_rules_v1.json"
RULE_KEYS = ("portion_standards", "yield_factors", "combo_rules", "density_bounds", "class_priors",
             "retention_factors", "estimate")
_CACHE_SECONDS = 300


@dataclass
class NutritionRules:
    version: int
    values: dict[str, Any] = field(default_factory=dict)

    @property
    def portion(self) -> dict:
        return self.values.get("portion_standards", {})

    def unit_grams(self, unit: str) -> float | None:
        g = self.portion.get("unit_grams", {}).get(unit)
        return float(g) if g is not None else None

    def is_piece_unit(self, unit: str) -> bool:
        return unit in self.portion.get("piece_units", [])

    def piece_grams(self, name_norm: str) -> float | None:
        """Weight of one piece of the named item; the longest matching key wins ("masala dosa" over "dosa")."""
        table = self.portion.get("piece_grams", {})
        hits = [k for k in table if re.search(rf"\b{re.escape(k)}\b", name_norm)]
        return float(table[max(hits, key=len)]) if hits else None

    def serving_grams(self, family: str) -> float:
        table = self.portion.get("family_serving_grams", {})
        return float(table.get(family, table.get("other", 150)))

    def word_number(self, word: str) -> float | None:
        v = self.portion.get("word_numbers", {}).get(word)
        return float(v) if v is not None else None

    def yield_factor(self, family: str) -> float:
        y = self.values.get("yield_factors", {})
        return float(y.get("by_family", {}).get(family, y.get("default", 1.0)))

    def density_bounds(self, family: str) -> tuple[float, float]:
        b = self.values.get("density_bounds", {})
        lo, hi = (b.get("by_family", {}) or {}).get(family) or b.get("fallback", [5, 900])
        return float(lo), float(hi)

    def class_prior(self, family: str) -> dict | None:
        """{"per_100g": {...}, "n": int, "family": str} for the family, else the all-dishes prior, else None."""
        priors = self.values.get("class_priors", {}).get("by_family", {})
        min_n = int(self.values.get("estimate", {}).get("min_family_support", 5))
        prior = priors.get(family)
        if prior and prior.get("n", 0) >= min_n:
            return {**prior, "family": family}
        overall = self.values.get("class_priors", {}).get("all")
        return {**overall, "family": "all dishes"} if overall else None

    def retention_pct(self, profile: str | None, nutrient: str) -> float | None:
        if not profile:
            return None
        row = self.values.get("retention_factors", {}).get("factors", {}).get(str(profile))
        v = (row or {}).get(nutrient)
        return float(v) if v is not None else None

    @property
    def estimate_uncertainty(self) -> float:
        return float(self.values.get("estimate", {}).get("uncertainty", 0.35))

    @property
    def estimate_ttl_days(self) -> int:
        return int(self.values.get("estimate", {}).get("ttl_days", 7))


def default_rules() -> NutritionRules:
    data = json.loads(DEFAULTS_PATH.read_text(encoding="utf-8"))
    return NutritionRules(version=int(data["version"]), values={k: data[k] for k in RULE_KEYS if k in data})


_cached: tuple[float, NutritionRules] | None = None


async def load_rules(repos: Any, *, refresh: bool = False) -> NutritionRules:
    """Bundled defaults overlaid with the active DB rows. The version is the highest active version, so the
    resolver cache key changes whenever any rule set is bumped."""
    global _cached
    if _cached and not refresh and time.monotonic() - _cached[0] < _CACHE_SECONDS:
        return _cached[1]
    rules = default_rules()
    active = await repos.food_graph.active_rules() if getattr(repos, "food_graph", None) else {}
    for key, row in active.items():
        rules.values[key] = row["value"]
        rules.version = max(rules.version, int(row["version"]))
    _cached = (time.monotonic(), rules)
    return rules
