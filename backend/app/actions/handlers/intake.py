"""Intake actions: draft_log, confirm_log, delete_meal, get_day."""
from __future__ import annotations

import datetime as dt
from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.actions.registry import ActionArgs, ActionResult, Conflict, NotFound, action, inverse
from app.db.repos.tasks import TaskRepo
from app.domain.vocab import Company, MealChannel, Slot
from app.services import intake_v3 as intake
from app.tasks.runner import TaskRunner


class DraftLogArgs(ActionArgs):
    text: str = Field(min_length=1, max_length=500)
    slot: Slot | None = None
    local_date: date | None = None


@action("draft_log", DraftLogArgs)
def draft_log(ctx, a: DraftLogArgs) -> ActionResult:
    """Read action that creates a durable `log_draft` task and runs it inline. The task row is committed
    before resolving so a crash mid-resolve leaves a resumable task (GET /api/tasks/active)."""
    intake.parse_local_date(a.local_date, ctx.conn, ctx.user_id)          # validate early
    t = TaskRunner.start(ctx.conn, kind="log_draft", user_id=ctx.user_id, idempotency_key=ctx.idempotency_key,
                         input={"text": a.text, "slot": a.slot, "local_date": a.local_date and a.local_date.isoformat()})
    ctx.conn.commit()
    runner: TaskRunner | None = ctx.services.get("runner")
    if runner is not None and t["status"] == "queued":
        t = runner.run_inline(ctx.conn, t)
    else:
        t = TaskRepo(ctx.conn).get(t["id"])
    out = {"task_id": str(t["id"]), "status": t["status"]}
    if t["status"] == "succeeded":
        out["card"] = t["result"]["card"]
        out["draft_id"] = t["result"]["card"]["draft_id"]
    elif t["status"] == "failed":
        out["error"] = t["error"]
    return ActionResult(out)


class MealContextArgs(BaseModel):
    """B8: optional context chips on a log; daypart/day_type/season/place are computed, never sent."""
    model_config = ConfigDict(extra="forbid")
    channel: MealChannel | None = None
    company: Company | None = None
    occasion: str | None = Field(default=None, max_length=40)


class ConfirmLogArgs(ActionArgs):
    draft_id: str = Field(min_length=1, max_length=64)
    context: MealContextArgs | None = None


def _load_draft(conn, user_id, draft_id: str) -> dict:
    try:
        tid = UUID(draft_id)
    except ValueError:
        raise NotFound("draft not found") from None
    t = TaskRepo(conn).get(tid, user_id)
    if t is None or t["kind"] != "log_draft":
        raise NotFound("draft not found")
    if t["status"] != "succeeded":
        raise Conflict(f"draft is {t['status']}", code="draft_not_ready")
    return t["result"]["card"]


@action("confirm_log", ConfirmLogArgs)
def confirm_log(ctx, a: ConfirmLogArgs) -> ActionResult:
    card = _load_draft(ctx.conn, ctx.user_id, a.draft_id)
    dup = ctx.conn.execute(
        """select result from public.action_log where user_id = %s and action = 'confirm_log'
              and args ->> 'draft_id' = %s and undone_at is null and id <> %s limit 1""",
        (ctx.user_id, a.draft_id, ctx.action_id)).fetchone()
    if dup:
        raise Conflict("this draft is already logged", code="draft_already_logged",
                       details={"meal_id": (dup["result"] or {}).get("meal_id")})
    d = date.fromisoformat(card["local_date"])
    meal = intake.create_meal(ctx.conn, ctx.user_id, slot=card["slot"], local_date=d, items=card["items"],
                              source=intake.LOG_SOURCE_BY_CHANNEL[ctx.channel], action_id=ctx.action_id,
                              context=a.context.model_dump(mode="json", exclude_none=True) if a.context else None)
    cancelled = intake.cancel_unchosen_followups(ctx.conn, ctx.user_id, d)
    intake.on_intake_changed(ctx.conn, ctx.user_id, d)
    return ActionResult(
        {"meal_id": str(meal["id"]), "local_date": d.isoformat(), "slot": meal["slot"],
         "items": [i["name"] for i in meal["items"]], "cancelled_followups": cancelled,
         "day": intake.day_summary(ctx.conn, ctx.user_id, d)},
        undo_payload={"meal_id": str(meal["id"]), "local_date": d.isoformat(), "cancelled_followups": cancelled},
        label=f"Logged {meal['slot']}")


@inverse("confirm_log")
def _undo_confirm_log(ctx, p: dict, row: dict) -> dict:
    d = date.fromisoformat(p["local_date"])
    gone = intake.soft_delete_meal(ctx.conn, ctx.user_id, UUID(p["meal_id"]))
    restored = intake.restore_reminders(ctx.conn, ctx.user_id, p.get("cancelled_followups") or [])
    intake.on_intake_changed(ctx.conn, ctx.user_id, d)
    return {"meal_id": p["meal_id"], "already_deleted": gone is None, "restored_followups": restored,
            "day": intake.day_summary(ctx.conn, ctx.user_id, d)}


class DeleteMealArgs(ActionArgs):
    meal_id: UUID


@action("delete_meal", DeleteMealArgs)
def delete_meal(ctx, a: DeleteMealArgs) -> ActionResult:
    m = intake.soft_delete_meal(ctx.conn, ctx.user_id, a.meal_id)
    if m is None:
        raise NotFound("meal not found or already deleted")
    intake.on_intake_changed(ctx.conn, ctx.user_id, m["local_date"])
    return ActionResult({"meal_id": str(m["id"]), "local_date": m["local_date"].isoformat(),
                         "day": intake.day_summary(ctx.conn, ctx.user_id, m["local_date"])},
                        undo_payload={"meal_id": str(m["id"]), "local_date": m["local_date"].isoformat()},
                        label="Deleted meal")


@inverse("delete_meal")
def _undo_delete_meal(ctx, p: dict, row: dict) -> dict:
    m = intake.restore_meal(ctx.conn, ctx.user_id, UUID(p["meal_id"]))
    if m is None:
        raise Conflict("meal is not deleted any more", code="undo_unavailable")
    d = date.fromisoformat(p["local_date"])
    intake.on_intake_changed(ctx.conn, ctx.user_id, d)
    return {"meal_id": p["meal_id"], "day": intake.day_summary(ctx.conn, ctx.user_id, d)}


class GetDayArgs(ActionArgs):
    date: dt.date | None = None


@action("get_day", GetDayArgs)
def get_day(ctx, a: GetDayArgs) -> ActionResult:
    d = intake.parse_local_date(a.date, ctx.conn, ctx.user_id)
    return ActionResult({"card": intake.day_summary(ctx.conn, ctx.user_id, d)})
