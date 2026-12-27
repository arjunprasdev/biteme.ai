"""Context Builder: the single snapshot every flow reads (ARCHITECTURE.md §2.3)."""
from app.core.timeutil import DEFAULT_SLOT_SHARE, meal_slot_for, now_local, remaining_slots
from app.db.repos import users
from app.domain.models import Targets, UserContext


def build(user_id: str) -> UserContext:
    p = users.ensure_profile(user_id)
    g = users.active_goal(user_id)
    stats = users.habit_stats(user_id) or {}
    today = users.today_totals(user_id)
    now = now_local(p["timezone"])
    slot = meal_slot_for(now)

    targets = None
    if g:
        targets = Targets(kcal=g["target_kcal"], protein_g=g["target_protein_g"], carbs_g=g["target_carbs_g"],
                          fat_g=g["target_fat_g"], fiber_g=g["target_fiber_g"])
    t = targets or Targets(kcal=2000, protein_g=60, carbs_g=250, fat_g=60)
    remaining = {"kcal": max(t.kcal - today.get("kcal", 0), 0),
                 "protein_g": max(t.protein_g - today.get("protein_g", 0), 0)}

    share = stats.get("slot_share") or DEFAULT_SLOT_SHARE
    left = remaining_slots(slot)
    frac = share.get(slot, 0.3) / max(sum(share.get(s, 0) for s in left), 0.01)
    kcal_budget = min(max(remaining["kcal"] * frac, 0.15 * t.kcal), 0.6 * t.kcal)
    protein_budget = max(remaining["protein_g"] * frac, 0.15 * t.protein_g)

    weekday = now.strftime("%a").lower()
    habits = {
        "cold_start": stats.get("days_logged", 0) < 3,
        "fried_share_7d": stats.get("fried_share_7d", 0),
        "weekday_overshoot_today": (stats.get("weekday_overshoot") or {}).get(weekday, 1.0),
        "top_cuisines": stats.get("top_cuisines", []),
        "liked_food_ids": [f["food_id"] for f in stats.get("top_foods", []) if f.get("food_id")],
        "protein_gap_avg_g": stats.get("protein_gap_avg_g", 0),
    }
    return UserContext(
        user_id=user_id, now_local=now.isoformat(), language_code=p["language_code"], diet=p["diet"],
        allergies=p["allergies"] or [], dislikes=p["dislikes"] or [], goal_type=g["type"] if g else None,
        targets=targets, today=today, remaining=remaining, meal_slot=slot,
        meal_budget={"kcal": round(kcal_budget), "protein_g": round(protein_budget)}, habits=habits)
