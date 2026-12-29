"""Helpers shared by action handlers."""
from __future__ import annotations

from typing import Any

from app.db.repos.context import ContextRepo
from app.services.nutrition.resolver import NutritionResolver


def resolver(ctx_or_services: Any, conn) -> NutritionResolver:
    """B6: when the research agent is configured, estimates request a background upgrade and the caller's open
    task (StepContext / ActionContext.task_id) becomes a watcher that receives `value.upgraded`."""
    services = getattr(ctx_or_services, "services", ctx_or_services)
    f = services.get("resolver_factory")
    r = f(conn) if f else NutritionResolver(conn)
    if hasattr(r, "on_provisional") and getattr(r, "on_provisional", None) is None:
        from app.services.research.upgrade import bind_hook
        r.on_provisional = bind_hook(services, conn, task_id=getattr(ctx_or_services, "task_id", None),
                                     user_id=getattr(ctx_or_services, "user_id", None))
    return r


def user_region_key(conn, user_id) -> str | None:
    """B8: stored location (GPS → IP → profile), else the profile region (never a provider call)."""
    from app.services.personal import location
    return location.current(conn, user_id)["region_key"]


def item_from_resolution(name: str, res) -> dict:
    return {"name": name, "quantity_g": round(res.portion.grams, 1) if res.portion else None,
            "food_id": res.food_id, "nutrition": res.nutrition.model_dump(mode="json")}
