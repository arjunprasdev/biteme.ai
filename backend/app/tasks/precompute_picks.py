"""`precompute_picks` task (B8): one step `compute` → home_picks_cache row for (user, local_date, slot)."""
from __future__ import annotations

from datetime import date

from app.services.personal import home_picks
from app.tasks.runner import StepDef, TaskDef, register_task


def _compute(sc) -> dict:
    inp = sc.input
    out = home_picks.compute(sc.conn, sc.task["user_id"], date.fromisoformat(inp["local_date"]), inp["slot"],
                             sc.services)
    card = out.pop("card", None)
    if card is not None:
        sc.emit("card", {"card": card})
    return out


register_task(TaskDef(
    kind="precompute_picks",
    steps=lambda inp: [StepDef("compute", _compute, key=lambda i: {"slot": i["slot"], "local_date": i["local_date"]})],
    finish=lambda inp, out: {"slot": inp["slot"], "local_date": inp["local_date"], **out["compute"]},
    max_attempts=2))
