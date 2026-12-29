"""Load B2 rule files (classification, nutrition_rules, meal_templates).

Runtime reads nutrition_rules from the DB (active version) when a connection is given, falling back to the
bundled JSON so pure functions and offline tests work identically."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parents[3] / "data" / "rules"
NUTRIENTS = ("kcal", "protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g", "sodium_mg", "sfa_g")
RULE_KEYS = ("density_bounds", "portion_standards", "macro_priors", "yield_factors", "combo_rules", "uncertainty")


@lru_cache
def bundled_rules() -> dict:
    raw = json.loads((DATA / "nutrition_rules_v1.json").read_text())
    return {k: raw[k] for k in RULE_KEYS}


@lru_cache
def classification() -> dict:
    return json.loads((DATA / "classification_v1.json").read_text())


@lru_cache
def meal_templates() -> dict:
    return json.loads((DATA / "meal_templates_v1.json").read_text())


def load_rules(conn=None) -> dict:
    """Active nutrition_rules from the DB, per key; missing keys fall back to the bundled v1 file."""
    rules = dict(bundled_rules())
    if conn is not None:
        from psycopg.rows import dict_row
        for r in conn.cursor(row_factory=dict_row).execute(
                "select key, value, version from public.nutrition_rules where active"):
            rules[r["key"]] = r["value"]
            rules.setdefault("_versions", {})[r["key"]] = r["version"]
    return rules


def rules_version(rules: dict) -> str:
    """Stable string used in resolution cache keys: changes when any active rule version changes."""
    v = rules.get("_versions") or {}
    return ",".join(f"{k}:{v.get(k, 'b1')}" for k in RULE_KEYS)


def family_value(table: dict, family: str | None):
    return table.get(family or "", table["_default"]) if family else table["_default"]
