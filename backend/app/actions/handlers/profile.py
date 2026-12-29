"""Profile actions: get_profile, update_goal, set_quiet_hours."""
from __future__ import annotations

import datetime as dt
from typing import Literal
from uuid import UUID

from pydantic import model_validator
from psycopg.types.json import Jsonb

from app.actions.registry import ActionArgs, ActionResult, Conflict, NoArgs, NotFound, action, inverse
from app.db.repos.context import ContextRepo

GoalType = Literal["lose_weight", "gain_muscle", "maintain", "manage_diabetes", "heart_health", "eat_balanced"]


def _profile(conn, user_id) -> dict:
    p = conn.execute(
        """select user_id, display_name, diet_pref, allergies, avoided_foods, cuisines, preferred_language, timezone,
                  quiet_start, quiet_end, location_consent, home_city, home_country
             from public.profiles where user_id = %s""", (user_id,)).fetchone()
    if p is None:
        raise NotFound("profile not found")
    return p


@action("get_profile", NoArgs)
def get_profile(ctx, a) -> ActionResult:
    p = _profile(ctx.conn, ctx.user_id)
    g = ctx.conn.execute("select id, type, targets, started_at from public.goals where user_id = %s and active",
                         (ctx.user_id,)).fetchone()
    loc = ContextRepo(ctx.conn).get_location(ctx.user_id)
    return ActionResult({
        "profile": {**{k: v for k, v in p.items() if k not in ("user_id", "quiet_start", "quiet_end")},
                    "quiet_hours": {"start": p["quiet_start"].strftime("%H:%M"), "end": p["quiet_end"].strftime("%H:%M")}},
        "goal": g and {"id": str(g["id"]), "type": g["type"], "targets": g["targets"],
                       "started_at": g["started_at"].isoformat()},
        "location": loc and {"city": loc["city"], "state": loc["state"], "country": loc["country"],
                             "region_key": loc["region_key"], "source": loc["source"]}})


class UpdateGoalArgs(ActionArgs):
    type: GoalType | None = None
    targets: dict[str, float] | None = None

    @model_validator(mode="after")
    def _one(self):
        if self.type is None and not self.targets:
            raise ValueError("give a goal type, targets, or both")
        for k, v in (self.targets or {}).items():
            if v < 0 or v > 20000:
                raise ValueError(f"target {k} out of range")
        return self


@action("update_goal", UpdateGoalArgs)
def update_goal(ctx, a: UpdateGoalArgs) -> ActionResult:
    """Deactivate the current goal and insert a new one (goals_one_active). Targets merge over the current
    ones. A type change without targets asks the `targets_for` service (MERGE: v1 Mifflin-St Jeor target
    computation + BMR floor, G14); without it the current targets are kept and `targets_recomputed=false`."""
    cur = ctx.conn.execute("select * from public.goals where user_id = %s and active for update",
                           (ctx.user_id,)).fetchone()
    if cur is None and a.type is None:
        raise Conflict("no active goal; a goal type is required", code="goal_type_required")
    new_type = a.type or cur["type"]
    base = dict(cur["targets"]) if cur else {}
    recomputed = False
    if a.type and (cur is None or a.type != cur["type"]) and ctx.services.get("targets_for"):
        base, recomputed = dict(ctx.services["targets_for"](ctx.conn, ctx.user_id, a.type)), True
    targets = {**base, **(a.targets or {})}
    validate = ctx.services.get("validate_targets")
    if validate:
        targets = validate(ctx.conn, ctx.user_id, new_type, targets)     # v1 floors; may raise ValueError
    if not targets:
        raise Conflict("targets could not be determined for a new goal", code="targets_required")
    if cur and cur["type"] == new_type and cur["targets"] == targets:
        return ActionResult({"goal_id": str(cur["id"]), "type": new_type, "targets": targets, "changed": False})
    if cur:
        ctx.conn.execute("update public.goals set active = false, ended_at = now() where id = %s", (cur["id"],))
    g = ctx.conn.execute("""insert into public.goals (user_id, type, targets) values (%s, %s, %s) returning *""",
                         (ctx.user_id, new_type, Jsonb(targets))).fetchone()
    ContextRepo(ctx.conn).invalidate_home_picks(ctx.user_id)
    return ActionResult({"goal_id": str(g["id"]), "type": new_type, "targets": targets, "changed": True,
                         "targets_recomputed": recomputed},
                        undo_payload={"new_goal_id": str(g["id"]), "prev_goal_id": cur and str(cur["id"])},
                        label="Updated goal")


@inverse("update_goal")
def _undo_goal(ctx, p: dict, row: dict) -> dict:
    n = ctx.conn.execute("""update public.goals set active = false, ended_at = now()
                             where id = %s and user_id = %s and active""",
                         (UUID(p["new_goal_id"]), ctx.user_id)).rowcount
    if not n:
        raise Conflict("goal changed again since; undo the newer change first", code="undo_unavailable")
    if p.get("prev_goal_id"):
        ctx.conn.execute("update public.goals set active = true, ended_at = null where id = %s and user_id = %s",
                         (UUID(p["prev_goal_id"]), ctx.user_id))
    ContextRepo(ctx.conn).invalidate_home_picks(ctx.user_id)
    return {"active_goal_id": p.get("prev_goal_id")}


class QuietHoursArgs(ActionArgs):
    start: dt.time
    end: dt.time

    @model_validator(mode="after")
    def _ne(self):
        if self.start == self.end:
            raise ValueError("start and end must differ")
        return self


@action("set_quiet_hours", QuietHoursArgs)
def set_quiet_hours(ctx, a: QuietHoursArgs) -> ActionResult:
    prev = ctx.conn.execute("select quiet_start, quiet_end from public.profiles where user_id = %s for update",
                            (ctx.user_id,)).fetchone()
    if prev is None:
        raise NotFound("profile not found")
    ctx.conn.execute("update public.profiles set quiet_start = %s, quiet_end = %s, updated_at = now() where user_id = %s",
                     (a.start, a.end, ctx.user_id))
    hm = lambda t: t.strftime("%H:%M")                     # noqa: E731
    return ActionResult({"quiet_hours": {"start": hm(a.start), "end": hm(a.end)}},
                        undo_payload={"start": hm(prev["quiet_start"]), "end": hm(prev["quiet_end"])},
                        label="Updated quiet hours")


@inverse("set_quiet_hours")
def _undo_quiet(ctx, p: dict, row: dict) -> dict:
    ctx.conn.execute("update public.profiles set quiet_start = %s, quiet_end = %s, updated_at = now() where user_id = %s",
                     (p["start"], p["end"], ctx.user_id))
    return {"quiet_hours": p}
