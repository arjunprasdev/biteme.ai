"""Bridge for keeping v2 URLs while routing their writes through the Action Registry (B3, task item 4).

The v1/v2 route modules are not in this overlay, so their request/response shapes are not reproduced
here. MERGE recipe — keep each v2 route function and its response model; replace only the body:

    @router.delete("/api/meals/{meal_id}")
    def delete_meal_v2(meal_id: UUID, request: Request, user=Depends(v1_user), conn=Depends(v1_conn)):
        out = run_v2_action(request, conn, user, "delete_meal", {"meal_id": str(meal_id)})
        return <v1 response built from out["result"]>         # unchanged v1 response shape

`run_v2_action` uses the client's Idempotency-Key when sent, otherwise a fresh key (no dedupe — same as
v2 today), and maps ActionError to HTTPException so v2 status codes stay meaningful.
"""
from __future__ import annotations

import uuid

from fastapi import HTTPException, Request

from app.actions.registry import ActionError

# v2 route -> action (args mapping is per route; see HANDOFF-B3 §v2 wrappers)
V2_ROUTE_ACTIONS: dict[tuple[str, str], str] = {
    ("POST", "/api/intake/parse"): "draft_log",
    ("POST", "/api/meals"): "confirm_log",            # v2 body carries items: create a draft from them first
    ("DELETE", "/api/meals/{meal_id}"): "delete_meal",
    ("PUT", "/api/me/targets"): "update_goal",        # {targets}
    ("PUT", "/api/me/profile"): "set_quiet_hours",    # only when quiet_start/quiet_end change; rest stays v1
    ("PUT", "/api/reminders/{rid}/choice"): "choose_dish",
    ("POST", "/api/reminders/{rid}/answer"): "answer_followup",
    ("POST", "/api/reminders/{rid}/dismiss"): "dismiss_followup",
    ("POST", "/api/home-choice"): "choose_dish",
    ("POST", "/api/menu-review"): "start_menu_review",
    ("POST", "/api/verified-menu"): "verify_menu",
}


def run_v2_action(request: Request, conn, user_id, name: str, args: dict, *, channel: str = "ui",
                  confirmed: bool = False) -> dict:
    rt = request.app.state.v3
    key = request.headers.get("Idempotency-Key") or f"v2:{uuid.uuid4()}"
    try:
        return rt.executor.execute(conn, user_id=user_id, name=name, args=args, idempotency_key=key,
                                   channel=channel, confirmed=confirmed)
    except ActionError as e:
        raise HTTPException(status_code=e.status, detail=e.to_dict()) from None
