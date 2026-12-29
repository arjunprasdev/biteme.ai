"""Action routes: POST /api/actions/{name} and POST /api/actions/{action_id}/undo; GET /api/actions (schemas)."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header
from fastapi.responses import JSONResponse

from app.actions.registry import ActionError, tool_schemas
from app.api.v3.deps import current_user_id, runtime
from app.core import obs, ratelimit, usage

router = APIRouter(tags=["actions"])


def _err(e: ActionError) -> JSONResponse:
    return JSONResponse(status_code=e.status, content={"error": e.to_dict()})


@router.get("/api/actions")
def list_actions(user=Depends(current_user_id)):
    return {"actions": tool_schemas()}


@router.post("/api/actions/{action_id}/undo")
def undo_action(action_id: UUID, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                x_action_channel: str = Header(default="ui"), user=Depends(current_user_id), rt=Depends(runtime)):
    """Same as POST /api/actions/undo {action_id}. Default key `undo:<id>` makes a double tap a replay."""
    return _run(rt, user, "undo", {"action_id": str(action_id)}, idempotency_key or f"undo:{action_id}",
                x_action_channel, False)


@router.post("/api/actions/{name}")
def run_action(name: str, args: dict | None = Body(default=None),
               idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
               x_action_channel: str = Header(default="ui"), x_confirm: str | None = Header(default=None),
               prefer: str | None = Header(default=None), user=Depends(current_user_id), rt=Depends(runtime)):
    """B9: AI actions (ratelimit.AI_ACTIONS) are rate limited per user → 429 rate_limited + Retry-After.
    Body = the action's args object. Writes need `Idempotency-Key`; confirm_write needs `X-Confirm: true`
    (without it: 409 needs_confirmation + prompt). Channel header: ui (default) | voice | assistant."""
    return _run(rt, user, name, args or {}, idempotency_key, x_action_channel,
                (x_confirm or "").lower() in ("1", "true", "yes"), "respond-async" in (prefer or "").lower())


def _run(rt, user, name, args, key, channel, confirmed, prefer_async=False):
    if channel not in ("ui", "voice", "assistant"):
        return JSONResponse(status_code=400, content={"error": {"code": "bad_channel", "message": channel}})
    limited = ratelimit.enforce(rt, user, ratelimit.AI_ACTIONS.get(name))       # B9: AI actions only
    if limited is not None:
        return limited
    try:
        with obs.scope(tool=name), usage.as_user(user), rt.factory() as c:
            return rt.executor.execute(c, user_id=user, name=name, args=args, idempotency_key=key,
                                       channel=channel, confirmed=confirmed, prefer_async=prefer_async)
    except ActionError as e:
        return _err(e)
    except ValueError as e:              # domain validation from services (e.g. future local_date)
        return JSONResponse(status_code=422, content={"error": {"code": "invalid", "message": str(e)}})
