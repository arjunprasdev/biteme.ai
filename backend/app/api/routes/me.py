from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.auth import CurrentUser, current_user
from app.db.repos import users
from app.domain.models import GoalCreate, ProfileUpdate
from app.services.habit import context, targets

router = APIRouter(prefix="/me", tags=["me"])


def _profile_out(p: dict) -> dict:
    return {k: (float(v) if k in ("height_cm", "weight_kg") and v is not None else v)
            for k, v in p.items() if k not in ("created_at", "updated_at")} | {"onboarded": p.get("onboarded_at") is not None}


@router.get("")
def me(u: CurrentUser = Depends(current_user)):
    ctx = context.build(u.id)
    p = users.ensure_profile(u.id)
    g = users.active_goal(u.id)
    return {"profile": _profile_out(p), "goal": g and {k: g[k] for k in ("id", "type", "target_kcal", "target_protein_g",
                                                                          "target_carbs_g", "target_fat_g", "target_fiber_g")},
            "context": ctx.model_dump(), "is_anonymous": u.is_anonymous}


@router.put("/profile")
def put_profile(body: ProfileUpdate, u: CurrentUser = Depends(current_user)):
    users.ensure_profile(u.id)
    return _profile_out(users.update_profile(u.id, body.model_dump()))


@router.get("/targets/preview")
def preview(goal_type: str, u: CurrentUser = Depends(current_user)):
    return targets.compute(users.ensure_profile(u.id), goal_type)


@router.post("/goal")
def set_goal(body: GoalCreate, u: CurrentUser = Depends(current_user)):
    p = users.ensure_profile(u.id)
    t = body.targets.model_dump() if body.targets else targets.compute(p, body.type)
    g = users.create_goal(u.id, body.type, t)
    users.add_event(u.id, "goal_changed", {"type": body.type, "targets": t})
    return g


class ConsentIn(BaseModel):
    kind: str
    granted: bool


@router.post("/consents")
def consent(body: ConsentIn, u: CurrentUser = Depends(current_user)):
    users.add_consent(u.id, body.kind, body.granted)
    return {"ok": True}
