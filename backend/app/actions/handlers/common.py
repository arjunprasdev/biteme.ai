"""Helpers shared by action handlers."""
from __future__ import annotations

from typing import Any

from app.db.repos.context import ContextRepo
from app.services.nutrition.resolver import NutritionResolver


def resolver(ctx_or_services: Any, conn) -> NutritionResolver:
    services = getattr(ctx_or_services, "services", ctx_or_services)
    f = services.get("resolver_factory")
    return f(conn) if f else NutritionResolver(conn)


def user_region_key(conn, user_id) -> str | None:
    loc = ContextRepo(conn).get_location(user_id)
    return loc["region_key"] if loc else None


def item_from_resolution(name: str, res) -> dict:
    return {"name": name, "quantity_g": round(res.portion.grams, 1) if res.portion else None,
            "food_id": res.food_id, "nutrition": res.nutrition.model_dump(mode="json")}
