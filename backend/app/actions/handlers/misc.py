"""resolve_nutrition, UI-only actions, undo, delete_history, and actions owned by later phases."""
from __future__ import annotations

import datetime as dt
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from app.actions.handlers.common import resolver, user_region_key
from app.actions.registry import ActionArgs, ActionResult, NoArgs, action, deferred
from app.domain.vocab import LocationConsent, Slot
from app.services import intake_v3 as intake


# ---- nutrition ----
class ResolveArgs(ActionArgs):
    dish: str = Field(min_length=1, max_length=120)
    portion: str | None = Field(default=None, max_length=60)
    place: str | None = Field(default=None, max_length=120)


@action("resolve_nutrition", ResolveArgs)
def resolve_nutrition(ctx, a: ResolveArgs) -> ActionResult:
    res = resolver(ctx, ctx.conn).resolve(a.dish, a.portion, a.place, user_region_key(ctx.conn, ctx.user_id))
    n = res.nutrition
    chip = {"card": "source_chip", "provenance": n.provenance if isinstance(n.provenance, str) else n.provenance.value,
            "label": f"{n.provenance} · {n.sources[0].title}" if n.sources else str(n.provenance),
            "sources": [s.model_dump(mode="json") for s in n.sources]}
    return ActionResult({"dish": a.dish, "nutrition": n.model_dump(mode="json"), "rung": res.rung,
                         "provenance_chain": res.chain, "card": chip})


# ---- UI-only: the client performs the effect; the server only validates + echoes ----
class NavigateArgs(ActionArgs):
    screen: str = Field(min_length=1, max_length=40, pattern=r"^[a-z][a-z0-9_\-/]*$")
    params: dict[str, Any] | None = None


@action("navigate", NavigateArgs)
def navigate(ctx, a: NavigateArgs) -> ActionResult:
    return ActionResult({"ui": {"type": "ui.navigate", "screen": a.screen, "params": a.params or {}}})


@action("open_camera", NoArgs)
def open_camera(ctx, a) -> ActionResult:
    return ActionResult({"ui": {"type": "open_camera"}})


# ---- undo as an action (voice: "undo that") ----
class UndoArgs(ActionArgs):
    action_id: UUID | None = None


@action("undo", UndoArgs)
def undo(ctx, a: UndoArgs) -> ActionResult:
    out = ctx.services["executor"].undo(ctx.conn, user_id=ctx.user_id, action_id=a.action_id, channel=ctx.channel)
    return ActionResult(out, label=None)


# ---- irreversible ----
class DeleteHistoryArgs(ActionArgs):
    before: dt.date | None = None


@action("delete_history", DeleteHistoryArgs,
        confirm_prompt=lambda a: (f"Permanently delete all meals logged before {a.before.isoformat()}?" if a.before
                                  else "Permanently delete your entire meal history?"))
def delete_history(ctx, a: DeleteHistoryArgs) -> ActionResult:
    n = ctx.conn.execute(
        "delete from public.meal_logs where user_id = %s and (%s::date is null or local_date < %s)",
        (ctx.user_id, a.before, a.before)).rowcount
    intake.on_intake_changed(ctx.conn, ctx.user_id, intake.user_now(ctx.conn, ctx.user_id).date())
    return ActionResult({"deleted_meals": n, "before": a.before and a.before.isoformat()})


# ---- typed now, implemented in later phases (answer 501 with the owning phase) ----
class RecommendArgs(ActionArgs):
    context: Literal["home", "restaurant"]
    anchor: str | None = Field(default=None, max_length=120)
    slot: Slot | None = None
    constraints: dict[str, Any] | None = None


class DishArgs(ActionArgs):
    dish: str = Field(min_length=1, max_length=120)


class CompareArgs(ActionArgs):
    a: str = Field(min_length=1, max_length=120)
    b: str = Field(min_length=1, max_length=120)


class WhatIfArgs(ActionArgs):
    items: list[str] = Field(min_length=1, max_length=12)


class RecallArgs(ActionArgs):
    query: str = Field(min_length=1, max_length=300)


class PatternsArgs(ActionArgs):
    context: str | None = Field(default=None, max_length=60)


class RememberArgs(ActionArgs):
    fact: str = Field(min_length=1, max_length=300)


class ForgetArgs(ActionArgs):
    memory_id: UUID


class SetLocationArgs(ActionArgs):
    consent: LocationConsent
    city: str | None = Field(default=None, max_length=80)


deferred("recommend_meals", RecommendArgs, "B4")
deferred("make_it_fit", DishArgs, "B4")
deferred("compare", CompareArgs, "B4")
deferred("what_if", WhatIfArgs, "B4")
deferred("explain_dish", DishArgs, "B4")
deferred("recall", RecallArgs, "B8")
deferred("my_patterns", PatternsArgs, "B8")
deferred("remember_preference", RememberArgs, "B8")
deferred("forget_preference", ForgetArgs, "B8")
deferred("set_location", SetLocationArgs, "B8")
deferred("delete_account_data", NoArgs, "B9")
