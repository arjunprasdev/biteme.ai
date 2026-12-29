"""`assistant_turn` task (B4): one user turn of the text assistant (and, from B5, the voice lounge).

Created by `POST /api/assistant/turn` with input
    {text, conversation_id, language, channel, route: Route.to_json(), confirmed?: bool}
`confirmed` is the only resume key (a parked confirm_write call). Step keys deliberately exclude it, so a
resume re-runs only the waiting tools step — never a model call or tool that already succeeded.
"""
from __future__ import annotations

from app.assistant import orchestrator as o
from app.tasks.runner import StepDef, TaskDef, register_task


def _k(i):
    return lambda inp: {"text": inp["text"], "conversation_id": inp["conversation_id"], "i": i}


def steps(inp: dict) -> list[StepDef]:
    s = [StepDef("open", o.step_open, key=_k(0))]
    if (inp.get("route") or {}).get("fast"):
        if (inp["route"]).get("tool"):
            s.append(StepDef("tool_1", o.step_fast_tool, key=_k(1)))
        s.append(StepDef("reply", o.step_fast_reply, key=_k(2)))
        return s
    for i in range(1, o.MAX_MODEL_STEPS + 1):
        s += [StepDef(f"model_{i}", o.make_model_step(i), key=_k(f"m{i}")),
              StepDef(f"tools_{i}", o.make_tools_step(i), key=_k(f"t{i}"))]
    s.append(StepDef("reply", o.step_partial_reply, key=_k("r")))
    return s


register_task(TaskDef(kind="assistant_turn", steps=steps, finish=o.collect_result, max_attempts=2,
                      resume_keys=frozenset({"confirmed"})))
