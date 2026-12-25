"""Rank dishes against the user's goal with Prism (calibrated probabilities)."""
from app.providers import decisions as d
from app.schemas.models import Dish, DishRecommendation, NutritionEstimate, Profile
from app.services import nutrition

PROTEIN_LEVELS = ["very low", "low", "moderate", "high", "very high"]


def rank(dishes: list[Dish], profile: Profile, day: dict, top_k: int = 3) -> list[DishRecommendation]:
    if not dishes:
        return []
    est: dict[str, NutritionEstimate] = {x.id: nutrition.lookup(x.name) for x in dishes}
    remaining_kcal = max(profile.kcal_target - day.get("kcal_high", 0), 0)

    state = {
        "user": {"goal": profile.goal, "diet": profile.diet, "allergies": profile.allergies,
                 "kcal_remaining_today": remaining_kcal,
                 "protein_eaten_today_g": day.get("protein_g", 0),
                 "protein_target_g": profile.protein_target_g},
        "dishes": [{"id": x.id, "name": x.name, "cooking_method": x.cooking_method,
                    "ingredients": x.likely_ingredients, "veg": x.veg,
                    "kcal_range": [est[x.id].kcal_low, est[x.id].kcal_high],
                    "protein_g": est[x.id].protein_g} for x in dishes],
    }
    questions: dict = {
        "best_pick": d.choice("Which single dish best fits this user's goal, diet and remaining budget?",
                              {x.id: x.name for x in dishes}),
    }
    for x in dishes:
        questions[f"fit_{x.id}"] = d.yes_no(
            f"Does dish {x.id} ({x.name}) fit the user's goal, diet and remaining calories for one meal?")
        questions[f"protein_{x.id}"] = d.score(f"Protein level of dish {x.id} ({x.name})", PROTEIN_LEVELS)

    ans = d.decide(state, questions)
    best = ans["best_pick"].get("choice")

    recs = []
    for x in dishes:
        p = ans.get(f"fit_{x.id}", {}).get("noul") or 0.0
        prot = ans.get(f"protein_{x.id}", {})
        legend = prot.get("legend") or {}
        level = legend.get(str(prot.get("score"))) if isinstance(legend, dict) else None
        recs.append(DishRecommendation(dish=x, nutrition=est[x.id], fit_probability=round(p, 3),
                                       protein_level=level,
                                       reason="best overall pick" if x.id == best else None))
    recs.sort(key=lambda r: (r.dish.id != best, -r.fit_probability))
    return recs[:top_k]
