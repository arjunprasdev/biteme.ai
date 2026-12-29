"""Follow-up actions: list_followups, choose_dish, answer_followup, dismiss_followup."""
from __future__ import annotations

from datetime import date
from uuid import UUID

from pydantic import Field, model_validator
from psycopg.types.json import Jsonb

from app.actions.handlers.common import item_from_resolution, resolver, user_region_key
from app.actions.registry import ActionArgs, ActionResult, Conflict, NoArgs, NotFound, action, inverse
from app.domain.contracts import Nutrition
from app.services import intake_v3 as intake
from app.services.reminders_v3 import schedule_followup

OPEN = ("scheduled", "sent")


def _card(r: dict) -> dict:
    p = r["payload"] or {}
    chosen = p.get("chosen")
    return {"card": "followup", "reminder_id": str(r["id"]),
            "prompt": f"Did you have {chosen['name']}?" if chosen and chosen.get("name") else "What did you have?",
            "chosen": chosen, "choices": p.get("choices", [])}


@action("list_followups", NoArgs)
def list_followups(ctx, a) -> ActionResult:
    rows = ctx.conn.execute(
        """select * from public.reminders where user_id = %s and kind = 'meal_followup' and status = any(%s)
              and expires_at > now() order by due_at""", (ctx.user_id, list(OPEN))).fetchall()
    return ActionResult({"followups": [_card(r) for r in rows]})


class ChooseDishArgs(ActionArgs):
    session_id: UUID
    reco_item_id: UUID


@action("choose_dish", ChooseDishArgs)
def choose_dish(ctx, a: ChooseDishArgs) -> ActionResult:
    it = ctx.conn.execute(
        """select i.id, i.name, s.slot from public.reco_items i join public.reco_sessions s on s.id = i.session_id
            where i.id = %s and i.session_id = %s and i.user_id = %s""",
        (a.reco_item_id, a.session_id, ctx.user_id)).fetchone()
    if it is None:
        raise NotFound("recommendation item not found")
    chosen = {"reco_item_id": str(it["id"]), "name": it["name"]}
    r, created = schedule_followup(ctx.conn, ctx.user_id, a.session_id, chosen=chosen, slot=it["slot"])
    prev = None if created else (r["payload"] or {}).get("chosen")
    if not created:
        r = ctx.conn.execute(
            """update public.reminders set payload = jsonb_set(coalesce(payload, '{}'), '{chosen}', %s)
                where id = %s returning *""", (Jsonb(chosen), r["id"])).fetchone()
    return ActionResult({"reminder": _card(r)},
                        undo_payload={"reminder_id": str(r["id"]), "created": created, "previous": prev},
                        label=f"Chose {it['name']}")


@inverse("choose_dish")
def _undo_choose(ctx, p: dict, row: dict) -> dict:
    rid = UUID(p["reminder_id"])
    if p["created"]:
        ctx.conn.execute("""update public.reminders set status = 'cancelled'
                             where id = %s and user_id = %s and status = 'scheduled'""", (rid, ctx.user_id))
    elif p["previous"] is None:
        ctx.conn.execute("update public.reminders set payload = payload - 'chosen' where id = %s and user_id = %s",
                         (rid, ctx.user_id))
    else:
        ctx.conn.execute("""update public.reminders set payload = jsonb_set(payload, '{chosen}', %s)
                             where id = %s and user_id = %s""", (Jsonb(p["previous"]), rid, ctx.user_id))
    return {"reminder_id": p["reminder_id"]}


class FollowupItem(ActionArgs):
    name: str = Field(min_length=1, max_length=120)
    portion: str | None = Field(default=None, max_length=60)
    reco_item_id: UUID | None = None


class AnswerFollowupArgs(ActionArgs):
    reminder_id: UUID
    items: list[FollowupItem] = Field(min_length=1, max_length=12)

    @model_validator(mode="before")
    @classmethod
    def _strings(cls, v):
        if isinstance(v, dict) and isinstance(v.get("items"), list):
            v = {**v, "items": [{"name": i} if isinstance(i, str) else i for i in v["items"]]}
        return v


def _lock_open(conn, user_id, rid) -> dict:
    r = conn.execute("select * from public.reminders where id = %s and user_id = %s for update",
                     (rid, user_id)).fetchone()
    if r is None:
        raise NotFound("follow-up not found")
    if r["status"] not in OPEN:
        raise Conflict(f"follow-up is {r['status']}", code="followup_closed")
    return r


def _item(ctx, it: FollowupItem, region: str | None) -> dict:
    """Server-side nutrition only: from the stored recommendation item when its nutrition satisfies the
    contract, otherwise resolved again by name."""
    if it.reco_item_id:
        ri = ctx.conn.execute("select * from public.reco_items where id = %s and user_id = %s",
                              (it.reco_item_id, ctx.user_id)).fetchone()
        if ri:
            try:
                n = Nutrition.model_validate({**(ri["nutrition"] or {}), "provenance": ri["provenance"],
                                              "confidence": float(ri["confidence"])})
                return {"name": ri["name"], "food_id": ri["food_id"], "reco_item_id": str(ri["id"]),
                        "quantity_g": None, "nutrition": n.model_dump(mode="json")}
            except ValueError:
                pass                       # v1 nutrition without sources: re-resolve below
    res = resolver(ctx, ctx.conn).resolve(it.name, it.portion, None, region)
    d = item_from_resolution(it.name, res)
    if it.reco_item_id:
        d["reco_item_id"] = str(it.reco_item_id)
    return d


@action("answer_followup", AnswerFollowupArgs)
def answer_followup(ctx, a: AnswerFollowupArgs) -> ActionResult:
    r = _lock_open(ctx.conn, ctx.user_id, a.reminder_id)
    region = user_region_key(ctx.conn, ctx.user_id)
    items = [_item(ctx, i, region) for i in a.items]
    sess = ctx.conn.execute("select slot from public.reco_sessions where id = %s", (r["reco_session_id"],)).fetchone() \
        if r["reco_session_id"] else None
    now = intake.user_now(ctx.conn, ctx.user_id)
    d = r["due_at"].astimezone(now.tzinfo).date() if r["due_at"] else now.date()
    slot = (r["payload"] or {}).get("slot") or (sess or {}).get("slot") or intake.default_slot(now)
    meal = intake.create_meal(ctx.conn, ctx.user_id, slot=slot, local_date=min(d, now.date()), items=items,
                              source="followup", reminder_id=r["id"], reco_session_id=r["reco_session_id"],
                              action_id=ctx.action_id)
    ctx.conn.execute("update public.reminders set status = 'answered', answered_at = now() where id = %s", (r["id"],))
    intake.on_intake_changed(ctx.conn, ctx.user_id, meal["local_date"])
    return ActionResult({"meal_id": str(meal["id"]), "reminder_id": str(r["id"]), "items": [i["name"] for i in items],
                         "day": intake.day_summary(ctx.conn, ctx.user_id, meal["local_date"])},
                        undo_payload={"meal_id": str(meal["id"]), "reminder_id": str(r["id"]),
                                      "prev_status": r["status"], "local_date": meal["local_date"].isoformat()},
                        label=f"Logged {slot}")


@inverse("answer_followup")
def _undo_answer(ctx, p: dict, row: dict) -> dict:
    intake.soft_delete_meal(ctx.conn, ctx.user_id, UUID(p["meal_id"]))
    ctx.conn.execute("""update public.reminders set status = %s, answered_at = null
                         where id = %s and user_id = %s and status = 'answered'""",
                     (p["prev_status"], UUID(p["reminder_id"]), ctx.user_id))
    d = date.fromisoformat(p["local_date"])
    intake.on_intake_changed(ctx.conn, ctx.user_id, d)
    return {"meal_id": p["meal_id"], "reminder_id": p["reminder_id"]}


class DismissFollowupArgs(ActionArgs):
    reminder_id: UUID


@action("dismiss_followup", DismissFollowupArgs)
def dismiss_followup(ctx, a: DismissFollowupArgs) -> ActionResult:
    r = _lock_open(ctx.conn, ctx.user_id, a.reminder_id)
    ctx.conn.execute("update public.reminders set status = 'dismissed' where id = %s", (r["id"],))
    return ActionResult({"reminder_id": str(r["id"]), "status": "dismissed"},
                        undo_payload={"reminder_id": str(r["id"]), "prev_status": r["status"]},
                        label="Dismissed follow-up")


@inverse("dismiss_followup")
def _undo_dismiss(ctx, p: dict, row: dict) -> dict:
    n = ctx.conn.execute("""update public.reminders set status = %s
                             where id = %s and user_id = %s and status = 'dismissed'""",
                         (p["prev_status"], UUID(p["reminder_id"]), ctx.user_id)).rowcount
    if not n:
        raise Conflict("follow-up changed since it was dismissed", code="undo_unavailable")
    return {"reminder_id": p["reminder_id"], "status": p["prev_status"]}
