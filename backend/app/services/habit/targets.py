"""Daily targets from profile + goal. Conservative, with hard safety floors.
Not medical advice; users with conditions are told to follow their clinician's plan."""
from __future__ import annotations

from datetime import date

from app.domain.models import Targets

ACTIVITY = {"sedentary": 1.2, "light": 1.375, "moderate": 1.55, "active": 1.725}
KCAL_FLOOR = {"female": 1200, "male": 1500, "other": 1300}


def resting_energy(profile: dict, today: date) -> float:
    w, h, by = profile.get("weight_kg"), profile.get("height_cm"), profile.get("birth_year")
    if not (w and h and by):
        return 0
    adjustment = {"male": 5, "female": -161}.get(profile.get("sex") or "other", -78)
    return 10 * float(w) + 6.25 * float(h) - 5 * max(16, today.year - int(by)) + adjustment


def energy_floor(profile: dict) -> int:
    return round(max(resting_energy(profile, date.today()), KCAL_FLOOR.get(profile.get("sex") or "other", 1300)))


def compute_targets(profile: dict, goal_type: str, *, today: date | None = None) -> Targets:
    today = today or date.today()
    w, h, by, sex = profile.get("weight_kg"), profile.get("height_cm"), profile.get("birth_year"), profile.get("sex") or "other"
    bmr = 0.0
    if w and h and by:
        bmr = resting_energy(profile,today)
        tdee = bmr * ACTIVITY.get(profile.get("activity_level") or "light", 1.375)
    else:
        w = w or 65
        tdee = 2000.0
    w = float(w)

    kcal = tdee
    protein = 1.0 * w
    carb_pct, fat_pct = 0.50, 0.28
    sugar, sodium, fibre = 25.0, 2000.0, 30.0
    if goal_type == "lose_weight":
        kcal = tdee - 400
        protein = 1.2 * w
    elif goal_type == "gain_muscle":
        kcal = tdee + 250
        protein = 1.6 * w
    elif goal_type == "manage_diabetes":
        carb_pct, fat_pct, sugar, fibre = 0.42, 0.30, 15.0, 35.0
        protein = 1.1 * w
    elif goal_type == "heart_health":
        fat_pct, sodium, fibre = 0.25, 1500.0, 35.0
    # Never prescribe below the estimated BMR or the absolute floor (ARCHITECTURE §0 G14).
    kcal = max(kcal, bmr, KCAL_FLOOR.get(sex, 1300))
    protein = min(protein, kcal * 0.35 / 4)
    carbs = kcal * carb_pct / 4
    fat = kcal * fat_pct / 9
    return Targets(kcal=round(kcal), protein_g=round(protein), carbs_g=round(carbs), fat_g=round(fat),
                   fibre_g=fibre, sugar_g=sugar, sodium_mg=sodium)
