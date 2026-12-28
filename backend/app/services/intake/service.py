"""Meal logging, Today's intake and follow-up answers. Every write re-computes the habit profile,
so the very next recommendation already reflects what the user actually ate."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from app.core.errors import AppError, NotFound
from app.db.repos import Repos
from app.domain.models import NUTRIENTS, MealLogIn
from app.services.habit.context import build_context, rebuild_habit_profile, sum_items
from app.services.nutrition.text import derive_tags
from app.services.timeutil import SLOTS, eaten_at_for_date, local_date, utcnow

log = logging.getLogger("intake")


async def log_meal(repos: Repos, user_id: str, body: MealLogIn, *, now: datetime | None = None) -> dict:
    now = now or utcnow()
    profile = await repos.users.get_profile(user_id) or {}
    tzname = profile.get("timezone")
    today_d = local_date(now, tzname)

    if body.local_date is not None:
        if body.local_date > today_d:
            raise AppError("Cannot log meals for a future date.", code="future_date", status=422)
        meal_date = body.local_date
        if body.eaten_at is not None:
            eaten_at = now if body.eaten_at > now + timedelta(minutes=5) else body.eaten_at
        elif meal_date == today_d:
            eaten_at = now
        else:
            eaten_at = eaten_at_for_date(meal_date, body.slot, tzname, profile.get("meal_times"))
    else:
        eaten_at = body.eaten_at or now
        if eaten_at > now + timedelta(minutes=5):
            eaten_at = now
        meal_date = local_date(eaten_at, tzname)

    items: list[dict] = []
    for it in body.items:
        items.append({"name": it.name.strip()[:120], "food_id": it.food_id, "reco_item_id": it.reco_item_id,
                      "servings": it.servings, "quantity_g": it.quantity_g,
                      "nutrition": {k: round(max(0.0, getattr(it.nutrition, k)), 1) for k in NUTRIENTS},
                      "tags": derive_tags(it.name), "provenance": it.provenance, "confidence": it.confidence})
    meal_id = await repos.meals.create(
        user_id, eaten_at=eaten_at, local_date=meal_date, slot=body.slot,
        location=body.location, source=body.source, reco_session_id=body.reco_session_id,
        reminder_id=body.reminder_id, note=body.note, items=items)

    await repos.users.add_event(user_id, "log_created", {"meal_id": meal_id, "source": body.source, "n": len(items),
                                                        "local_date": meal_date.isoformat()})
    for item in items:
        if item.get("reco_item_id"):
            await repos.users.add_event(user_id, "reco_item_chosen", {"reco_item_id": item["reco_item_id"],
                                                                      "session_id": body.reco_session_id})
    if body.reminder_id:
        await repos.users.add_event(user_id, "followup_answered", {"reminder_id": body.reminder_id, "ate": True})
    elif meal_date == today_d:
        # Logged today on their own -> a pending follow-up for a recent recommendation is redundant.
        await repos.reminders.cancel_open_followups(user_id, created_after=now - timedelta(hours=4))
    await rebuild_habit_profile(repos, user_id, now=now)
    return {"meal_id": meal_id, "local_date": meal_date.isoformat()}


async def delete_meal(repos: Repos, user_id: str, meal_id: str) -> None:
    if not await repos.meals.soft_delete(user_id, meal_id):
        raise NotFound("Meal not found")
    await repos.users.add_event(user_id, "log_deleted", {"meal_id": meal_id})
    await rebuild_habit_profile(repos, user_id)


async def today(repos: Repos, user_id: str, *, now: datetime | None = None, day: date | None = None) -> dict:
    now = now or utcnow()
    ctx = await build_context(repos, user_id, now=now)
    today_d = local_date(now, ctx.profile.get("timezone"))
    d = day or today_d
    if d > today_d:
        raise AppError("Cannot view future dates.", code="future_date", status=422)
    is_today = d == today_d
    meals = await repos.meals.list_range(user_id, d, d)
    by_slot: dict[str, list[dict]] = {s: [] for s in SLOTS}
    for m in sorted(meals, key=lambda m: m["eaten_at"]):
        m["totals"] = sum_items([m])
        by_slot.setdefault(m["slot"], []).append(m)
    consumed = ctx.consumed if is_today else sum_items(meals)
    remaining = ctx.remaining if is_today else {
        k: round(float(ctx.targets.get(k, 0) or 0) - consumed.get(k, 0), 1)
        for k in ("kcal", "protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g", "sodium_mg")
    }
    pending = await repos.reminders.pending_for_user(user_id, now) if is_today else []
    upcoming = await repos.reminders.upcoming_for_user(user_id, now) if is_today else []
    return {
        "date": d.isoformat(),
        "goal_type": ctx.goal_type,
        "targets": ctx.targets,
        "consumed": consumed,
        "remaining": remaining,
        "current_slot": ctx.slot,
        "meal_budget_kcal": ctx.meal_budget_kcal if is_today else 0,
        "meals_by_slot": by_slot,
        "pending_followups": [_reminder_view(r) for r in pending + [r for r in upcoming if (r.get("payload") or {}).get("chosen_id")]],
        "next_followup_at": upcoming[0]["due_at"] if upcoming else None,
        "habit": {"confidence": ctx.habit_stats.get("confidence", "cold"),
                  "streak_days": ctx.habit_stats.get("streak_days", 0),
                  "insights": ctx.insights[:4]},
    }


def _reminder_view(r: dict) -> dict:
    p = r.get("payload") or {}
    return {"chosen_id": p.get("chosen_id"), "chosen_name": p.get("chosen_name"), "id": r["id"], "status": r["status"], "due_at": r["due_at"], "title": p.get("title"),
            "body": p.get("body"), "reco_kind": p.get("reco_kind"), "slot": p.get("slot"),
            "top_names": p.get("top_names", []), "session_id": r.get("reco_session_id")}


async def reminder_detail(repos: Repos, user_id: str, rid: str) -> dict:
    r = await repos.reminders.get(user_id, rid)
    if not r:
        raise NotFound("Reminder not found")
    items = await repos.recos.get_items(user_id, r["reco_session_id"]) if r.get("reco_session_id") else []
    view = _reminder_view(r)
    ids = list({item["food_id"] for item in items if item.get("food_id") is not None})
    weights = {food["id"]: food.get("serving_g") for food in await repos.foods.by_ids(ids)} if ids else {}
    view["choices"] = [{**item, "serving_g": weights.get(item.get("food_id"))} for item in items]
    view["answerable"] = r["status"] in ("scheduled", "sending", "sent")
    return view


async def dismiss_reminder(repos: Repos, user_id: str, rid: str, *, skipped_meal: bool) -> None:
    if not await repos.reminders.set_status(user_id, rid, "dismissed"):
        raise NotFound("Reminder is no longer open")
    await repos.users.add_event(user_id, "followup_answered", {"reminder_id": rid, "ate": False,
                                                               "skipped_meal": skipped_meal})
    await rebuild_habit_profile(repos, user_id)
