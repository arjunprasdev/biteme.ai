"""Nutrition lookup: Katori CSV (CC BY 4.0) first, LLM estimate as fallback.
Download the full CSV from https://getkatori.com/data into data/katori.csv.
Expected columns include: dish, preparation, serving, serving_g, kcal, protein_g, carbs_g, fat_g."""
import csv
import difflib
import os
from functools import lru_cache

from app.core.config import get_settings
from app.providers import llm
from app.schemas.models import NutritionEstimate

SPREAD = 0.15  # +/- range around a reference value; restaurant portions vary


@lru_cache
def _rows() -> list[dict]:
    path = get_settings().nutrition_csv_path
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def lookup(dish: str, preparation: str = "restaurant") -> NutritionEstimate:
    rows = _rows()
    names = list({r["dish"] for r in rows})
    match = difflib.get_close_matches(dish.lower(), [n.lower() for n in names], n=1, cutoff=0.6)
    if match:
        cands = [r for r in rows if r["dish"].lower() == match[0]]
        row = next((r for r in cands if r.get("preparation") == preparation), cands[0])
        kcal = float(row["kcal"])
        return NutritionEstimate(
            kcal_low=int(kcal * (1 - SPREAD)), kcal_high=int(kcal * (1 + SPREAD)),
            protein_g=float(row.get("protein_g") or 0), fat_g=float(row.get("fat_g") or 0),
            carbs_g=float(row.get("carbs_g") or 0),
            source=f"katori:{row['dish']}/{row.get('preparation')}", confidence="high")
    return _llm_estimate(dish, preparation)


def _llm_estimate(dish: str, preparation: str) -> NutritionEstimate:
    data = llm.chat_json(
        "You are an Indian nutrition estimator. Estimate one standard serving.",
        f'Dish: "{dish}", prepared at a {preparation}. Return '
        '{"kcal_low":int,"kcal_high":int,"protein_g":number,"fat_g":number,"carbs_g":number}',
        temperature=0)
    return NutritionEstimate(**{k: data.get(k) for k in
                                ("kcal_low", "kcal_high", "protein_g", "fat_g", "carbs_g")},
                             source="llm_estimate", confidence="low")
