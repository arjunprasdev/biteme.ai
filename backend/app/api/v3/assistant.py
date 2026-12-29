"""POST /api/assistant/turn (B4) — one text-assistant turn as a durable `assistant_turn` task, streamed as SSE.

Request body: {"text": str(1..1000), "conversation_id"?: uuid, "language"?: "en-IN", "stream"?: true}
Headers: `Idempotency-Key` (optional; a retried POST with the same key returns the same task/stream).
B9: rate limited per user (bucket `assistant`) → 429 `rate_limited` + Retry-After.

Response (stream=true, default): `text/event-stream` of the task's events from seq 1 (CONTRACTS §4.1):
    task.started → ack → [tool.started → tool.finished → card…] → text.delta… → task.finished
plus `X-Task-Id` and `X-Conversation-Id` headers. Reconnect with GET /api/tasks/{task_id}/events +
Last-Event-ID. stream=false → JSON {task_id, conversation_id, events_url, route}.

The route (heuristics / Decisions API) is decided here (< 5 ms heuristics) so the ack is committed with
the task row and reaches the client first. The turn then runs immediately in a background thread
(`run_inline` claims it only if still queued, so the in-process worker can never double-run it).
"""
from __future__ import annotations

import logging
import threading
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.api.v3.deps import current_user_id, runtime
from app.api.v3.tasks import event_stream
from app.core import ratelimit
from app.assistant.prompts import ack_for
from app.assistant.router import Router
from app.db.repos.memory import MemoryRepo
from app.db.repos.tasks import TaskRepo
from app.domain.contracts import EventType
from app.tasks.runner import TaskRunner

router = APIRouter(tags=["assistant"])
log = logging.getLogger("biteme.assistant")


class TurnIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    conversation_id: UUID | None = None
    language: str = Field(default="en-IN", max_length=12)
    stream: bool = True


def _conversation(c, user, body: TurnIn) -> dict:
    mem = MemoryRepo(c)
    if body.conversation_id:
        row = c.execute("""select * from public.conversation_state where id = %s and user_id = %s
                             and expires_at > now()""", (body.conversation_id, user)).fetchone()
        if row:
            return row
    return mem.get_or_create_conversation(user, "text", body.language)


def _kick(rt, task: dict) -> None:
    def go():
        try:
            with rt.factory() as c:
                rt.runner.run_inline(c, task)
        except Exception:                                    # noqa: BLE001 — the worker will pick it up
            log.exception("inline assistant turn failed to start; worker will retry")
    threading.Thread(target=go, daemon=True, name=f"turn-{task['id']}").start()


@router.post("/api/assistant/turn")
def assistant_turn(body: TurnIn, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                   user=Depends(current_user_id), rt=Depends(runtime)):
    if idempotency_key is not None and not (1 <= len(idempotency_key) <= 200):
        return JSONResponse(status_code=400, content={"error": {"code": "bad_idempotency_key",
                                                                "message": "1-200 chars"}})
    limited = ratelimit.enforce(rt, user, "assistant")                      # B9
    if limited is not None:
        return limited
    rtr: Router = rt.services.get("router") or Router()
    with rt.factory() as c:
        conv = _conversation(c, user, body)
        route = rtr.route(body.text, conv["working"] or {})
        inp = {"text": body.text.strip(), "conversation_id": str(conv["id"]), "language": body.language,
               "channel": "text", "route": route.to_json()}
        t = TaskRunner.start(c, kind="assistant_turn", user_id=user, input=inp, idempotency_key=idempotency_key)
        if t["created"] and route.intent != "smalltalk":
            TaskRepo(c).append_event(t["id"], EventType.ack.value,
                                     {"text": ack_for(route.tool if route.fast else None)})
        c.commit()
    if t["status"] == "queued":
        _kick(rt, t)
    if not body.stream:
        return {"task_id": str(t["id"]), "conversation_id": inp["conversation_id"],
                "events_url": f"/api/tasks/{t['id']}/events", "route": route.to_json()}
    resp = event_stream(rt, t["id"], 0)
    resp.headers["X-Conversation-Id"] = inp["conversation_id"]
    return resp
