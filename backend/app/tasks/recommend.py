"""`home_reco` / `menu_rank` tasks: progressive recommendation envelopes over SSE (B4).

Events (live, CONTRACTS §4.1): ack {text: context chip} → card {reco_item} per verified item, in final
order → task.finished with result {card: reco_list}. A crash re-runs the single step; its live events
repeat with the same step_no (clients replace them).
"""
from __future__ import annotations

from app.domain.contracts import EventType
from app.services.reco import service
from app.tasks.runner import PermanentStepError, StepDef, TaskDef, register_task


def _recommend(ctx) -> dict:
    inp = ctx.input
    try:
        out = service.run(ctx.conn, ctx.user_id, context=inp["context"], anchor=inp.get("anchor"),
                          slot=inp.get("slot"), constraints=inp.get("constraints") or {}, services=ctx.services,
                          emit=lambda t, d: ctx.emit_live(EventType(t), d))
    except service.NoMenu as e:
        raise PermanentStepError("menu_not_ready", str(e)) from None
    ctx.emit(EventType.card, {"card": out["card"]})          # final list commits with the checkpoint
    return out


for _kind in ("home_reco", "menu_rank"):
    register_task(TaskDef(kind=_kind, steps=lambda inp: [StepDef("recommend", _recommend)],
                          finish=lambda inp, out: out["recommend"], max_attempts=2))
