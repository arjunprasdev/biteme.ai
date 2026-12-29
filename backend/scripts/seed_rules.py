"""Seed nutrition_rules v1 (activate) and meal_templates from data/rules/*.json. Idempotent.
  python -m scripts.seed_rules --dsn $DB"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db.repos.food_graph import FoodGraphRepo  # noqa: E402
from app.services.nutrition.rules import RULE_KEYS, bundled_rules, meal_templates  # noqa: E402


def seed(conn) -> dict:
    repo = FoodGraphRepo(conn)
    rules = bundled_rules()
    for k in RULE_KEYS:
        repo.put_rule(k, 1, rules[k], activate=True)
    tpl = meal_templates()["templates"]
    for t in tpl:
        repo.upsert_template(t)
    return {"rules": len(RULE_KEYS), "templates": len(tpl)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    a = ap.parse_args()
    with psycopg.connect(a.dsn, row_factory=dict_row) as c:
        print(seed(c))
        c.commit()
