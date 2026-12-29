"""Task routes: active list (resume cards), SSE events with replay, resume, cancel."""
from __future__ import annotations

import time
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse

from app.api.v3.deps import current_user_id, runtime
from app.db.repos.tasks import TaskRepo
from app.domain.contracts import EventEnvelope
from app.tasks.runner import cancel_task, resume_task

router = APIRouter(tags=["tasks"])
TERMINAL = {"succeeded", "partially_succeeded", "failed", "cancelled"}


def _summary(c, t: dict) -> dict[str, Any]:
    step = c.execute("""select step_no, name, status from public.ai_task_steps where task_id = %s
                         order by step_no desc limit 1""", (t["id"],)).fetchone()
    last = c.execute("select coalesce(max(seq), 0) s from public.ai_task_events where task_id = %s",
                     (t["id"],)).fetchone()["s"]
    out = {"task_id": str(t["id"]), "kind": t["kind"], "status": t["status"], "cursor": t["cursor"],
           "step": step and {"no": step["step_no"], "name": step["name"], "status": step["status"]},
           "error": t["error"], "updated_at": t["updated_at"].isoformat(), "last_seq": last}
    if t["status"] == "waiting_user":
        w = c.execute("""select data from public.ai_task_events where task_id = %s and type = 'waiting_user'
                          order by seq desc limit 1""", (t["id"],)).fetchone()
        out["waiting"] = w and w["data"]
    if t["status"] in ("succeeded", "partially_succeeded"):
        out["result"] = t["result"]
    return out


@router.get("/api/tasks/active")
def active_tasks(user=Depends(current_user_id), rt=Depends(runtime)):
    with rt.factory() as c:
        return {"tasks": [_summary(c, t) for t in TaskRepo(c).list_active(user)]}


@router.get("/api/tasks/{task_id}")
def get_task(task_id: UUID, user=Depends(current_user_id), rt=Depends(runtime)):
    with rt.factory() as c:
        t = TaskRepo(c).get_visible(task_id, user)
        if t is None:
            raise HTTPException(404, "task not found")
        return _summary(c, t)


def _sse(e: dict) -> str:
    env = EventEnvelope(task_id=e["task_id"], seq=e["seq"], type=e["type"], ts=e["created_at"], data=e["data"])
    return f"id: {e['seq']}\nevent: {e['type']}\ndata: {env.model_dump_json()}\n\n"


@router.get("/api/tasks/{task_id}/events")
def task_events(task_id: UUID, after: int | None = Query(default=None, ge=0),
                last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
                user=Depends(current_user_id), rt=Depends(runtime)):
    """Replays events with seq > Last-Event-ID (or ?after=), then follows live until the task ends or parks
    (`task.finished` / `task.failed` / `waiting_user`), or `sse_max_seconds` passes — EventSource then
    reconnects with Last-Event-ID and nothing is lost or duplicated."""
    try:
        start = max(int(last_event_id) if last_event_id else 0, after or 0)
    except ValueError:
        start = after or 0
    with rt.factory() as c:
        if TaskRepo(c).get_visible(task_id, user) is None:
            raise HTTPException(404, "task not found")
    return event_stream(rt, task_id, start)


def event_stream(rt, task_id: UUID, start: int = 0) -> StreamingResponse:
    """Shared by GET /api/tasks/{id}/events and POST /api/assistant/turn (B4)."""
    s = rt.settings

    def gen():
        seq, deadline, last_ping = start, time.monotonic() + s.sse_max_seconds, time.monotonic()
        yield "retry: 1500\n\n"
        with rt.factory(autocommit=True) as c:
            repo = TaskRepo(c)
            while True:
                # status FIRST: a terminal status and its final event commit together, so events read
                # after seeing the status are guaranteed to include that final event.
                status = repo.get(task_id)["status"]
                evs = repo.events_since(task_id, seq, limit=500)
                for e in evs:
                    seq = e["seq"]
                    yield _sse(e)
                if (status in TERMINAL or status == "waiting_user") and len(evs) < 500:
                    return
                now = time.monotonic()
                if now > deadline:
                    return
                if now - last_ping > 15:
                    last_ping = now
                    yield ": ping\n\n"
                time.sleep(s.sse_poll_seconds)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                                      "X-Task-Id": str(task_id)})


@router.post("/api/tasks/{task_id}/resume")
def resume(task_id: UUID, body: dict | None = Body(default=None), user=Depends(current_user_id),
           rt=Depends(runtime)):
    """Body: {"input": {...}} — only the task kind's resume keys are accepted (menu_review: `edits`)."""
    with rt.factory() as c:
        row = resume_task(c, task_id, user, (body or {}).get("input"))
        if row is None:
            t = TaskRepo(c).get(task_id, user)
            if t is None:
                raise HTTPException(404, "task not found")
            raise HTTPException(409, {"code": "not_resumable", "status": t["status"]})
        c.commit()
        return _summary(c, row)


@router.post("/api/tasks/{task_id}/cancel")
def cancel(task_id: UUID, user=Depends(current_user_id), rt=Depends(runtime)):
    with rt.factory() as c:
        row = cancel_task(c, task_id, user)
        if row is None:
            t = TaskRepo(c).get(task_id, user)
            if t is None:
                raise HTTPException(404, "task not found")
            raise HTTPException(409, {"code": "not_cancellable", "status": t["status"]})
        c.commit()
        return _summary(c, row)
