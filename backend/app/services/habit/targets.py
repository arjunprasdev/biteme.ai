"""Goal targets (ARCHITECTURE.md §2.4). Mifflin-St Jeor BMR x activity; never below BMR."""
from datetime import date

ACTIVITY = {"sedentary": 1.2, "light": 1.375, "moderate": 1.55, "active": 1.725, "very_active": 1.9}


def bmr(sex: str | None, age: int, height_cm: float, weight_kg: float) -> float:
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age
    return base + (5 if sex == "male" else -161 if sex == "female" else -78)


def compute(profile: dict, goal_type: str) -> dict:
    w = float(profile.get("weight_kg") or 65)
    h = float(profile.get("height_cm") or 165)
    age = date.today().year - int(profile.get("birth_year") or 1995)
    b = bmr(profile.get("sex"), age, h, w)
    maint = b * ACTIVITY.get(profile.get("activity_level") or "light", 1.375)
    kcal = {"weight_loss": maint * 0.85, "muscle_gain": maint * 1.10}.get(goal_type, maint)
    kcal = max(kcal, b, 1200)                      # safety floor
    p_per_kg = 1.6 if goal_type in ("muscle_gain", "high_protein") else 1.0
    protein = w * p_per_kg
    fat = kcal * 0.27 / 9
    carbs = max((kcal - protein * 4 - fat * 9) / 4, 0)
    return {"kcal": int(round(kcal / 10) * 10), "protein_g": int(round(protein)), "carbs_g": int(round(carbs)),
            "fat_g": int(round(fat)), "fiber_g": 30, "bmr": int(b), "maintenance": int(maint)}
