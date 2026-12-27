"""Shared user context. Every recommender, the intake screen and the voice agent build on this —
there is exactly one place that decides targets, remaining budget and which habit nudges apply."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

from app.db.repos import Repos
from app.domain.models import NUTRIENTS, Targets
from app.services.habit.targets import compute_targets
from app.services.timeutil import SLOT_SHARE, local_date, remaining_slots, slot_for, utcnow


@dataclass
class UserContext:
    user_id: str
    profile: dict
    goal_type: str
    targets: dict
    consumed: dict
    remaining: dict
    slot: str
    meal_budget_kcal: float
    habit_stats: dict = field(default_factory=dict)
    nudges: list[str] = field(default_factory=list)
    insights: list[dict] = field(default_factory=list)
    language: str = "en-IN"

    def snapshot(self) -> dict:
        d = asdict(self)
        d.pop("profile")
        d["diet_pref"] = self.profile.get("diet_pref")
        return d


def sum_items(meals: list[dict]) -> dict:
    tot = {k: 0.0 for k in NUTRIENTS}
    for m in meals:
        for it in m.get("items") or []:
            for k in NUTRIENTS:
                tot[k] += float((it.get("nutrition") or {}).get(k) or 0)
    return {k: round(v, 1) for k, v in tot.items()}


def meal_budget(targets: dict, consumed: dict, slot: str) -> float:
    remaining = max(0.0, float(targets["kcal"]) - consumed["kcal"])
    slots = remaining_slots(slot)
    share = SLOT_SHARE[slot] / sum(SLOT_SHARE[s] for s in slots)
    planned = float(targets["kcal"]) * SLOT_SHARE[slot] * 1.15
    return round(max(150.0, min(remaining * share if len(slots) > 1 else remaining, planned)), 0)


async def build_context(repos: Repos, user_id: str, *, now: datetime | None = None,
                        slot: str | None = None) -> UserContext:
    now = now or utcnow()
    profile = await repos.users.get_profile(user_id) or {"user_id": user_id, "diet_pref": "veg", "timezone": "Asia/Kolkata"}
    goal = await repos.users.get_active_goal(user_id)
    goal_type = goal["type"] if goal else "eat_balanced"
    targets = (goal or {}).get("targets") or compute_targets(profile, goal_type).model_dump()
    targets = Targets(**targets).model_dump()
    tzname = profile.get("timezone")
    today = local_date(now, tzname)
    meals = await repos.meals.list_range(user_id, today, today)
    consumed = sum_items(meals)
    remaining = {k: round(float(targets.get(k, 0) or 0) - consumed.get(k, 0), 1) for k in
                 ("kcal", "protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g", "sodium_mg")}
    slot = slot or slot_for(now, tzname, profile.get("meal_times"))
    habit = await repos.habits.get(user_id) or {}
    stats = habit.get("stats") or {}
    insights = [i for i in habit.get("insights") or [] if (habit.get("feedback") or {}).get(i["id"]) is not False]
    nudges = [i["nudge"] for i in insights if i.get("nudge")] if stats.get("confidence") in ("warming", "established") else []
    return UserContext(user_id=user_id, profile=profile, goal_type=goal_type, targets=targets, consumed=consumed,
                       remaining=remaining, slot=slot, meal_budget_kcal=meal_budget(targets, consumed, slot),
                       habit_stats=stats, nudges=nudges, insights=insights,
                       language=profile.get("preferred_language") or "en-IN")


async def rebuild_habit_profile(repos: Repos, user_id: str, *, now: datetime | None = None) -> dict:
    from app.services.habit.profile_builder import build_habit_profile
    now = now or utcnow()
    profile = await repos.users.get_profile(user_id) or {}
    tzname = profile.get("timezone")
    today = local_date(now, tzname)
    meals = await repos.meals.list_range(user_id, today - timedelta(days=27), today)
    events = await repos.users.list_events(user_id, now - timedelta(days=28))
    goal = await repos.users.get_active_goal(user_id)
    targets = (goal or {}).get("targets") or compute_targets(profile, (goal or {}).get("type", "eat_balanced")).model_dump()
    stats, insights = build_habit_profile(meals, events, targets, today=today, tzname=tzname)
    await repos.habits.upsert(user_id, stats, insights)
    return {"stats": stats, "insights": insights}
