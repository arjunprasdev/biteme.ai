"""resolve_dish (B6) — one global research task per dish; system-owned (user_id NULL).

Steps (each a checkpoint):
  check     the ladder again without cache: if the dish now resolves (an ingest, or another task's record),
            skip the agent.
  research  Managed Agents session: id saved with set_external_ref BEFORE streaming (a restarted worker
            re-attaches to the same session and never starts a second one). The worker answers every
            function-call request in-process (app.services.research.tools) and submits the results.
            Records written by submit_food_record commit with this step's checkpoint.
  publish   accepted → re-run the ladder for every provisional resolution of the dish under its original key
            (same resolution_id) and append `value.upgraded` here and to every watching task.
The user already holds a labelled provisional value (< 1 s, from the resolver); nothing here is on the
user-waiting path. Task input: dish, dish_norm, portion, place, region_key — the agent job is only
{dish, portion, region_key} (guard.assert_job_clean).

nightly_resolve — one step: research tasks for the top-N provisional dishes per active region.
"""
from __future__ import annotations

import os

from app.agents.nutrition_research import job_input
from app.domain.vocab import TaskKind
from app.services.nutrition.resolver import NutritionResolver
from app.services.research import nightly
from app.services.research.guard import assert_job_clean
from app.services.research.harness import run_research
from app.services.research.tools import ResearchTools
from app.services.research.upgrade import publish
from app.tasks.runner import PermanentStepError, StepDef, TaskDef, register_task


def _max_rounds() -> int:
    return int(os.environ.get("BITEME_RESEARCH_MAX_ROUNDS", "12"))


def _check(ctx) -> dict:
    i = ctx.input
    res = NutritionResolver(ctx.conn).compute(i["dish"], i.get("portion"), i.get("place"), i.get("region_key"))
    return {"skip": res.rung != "estimate", "rung": res.rung}


def _prior_ref(ctx) -> str | None:
    r = ctx.conn.execute("select external_ref from public.ai_task_steps where task_id = %s and step_no = %s",
                         (ctx.task_id, ctx.step_no)).fetchone()
    return r["external_ref"] if r else None


def _research(ctx) -> dict:
    i = ctx.input
    if ctx.outputs["check"].get("skip"):
        return {"outcome": "already_resolvable", "rung": ctx.outputs["check"]["rung"]}
    done = ctx.conn.execute("""select kind, food_id, product_id from public.research_submissions
                                where task_id = %s and outcome = 'accepted' order by id desc limit 1""",
                            (ctx.task_id,)).fetchone()
    if done:                                        # accepted before a crash; the record is already committed
        return {"outcome": "accepted", "kind": done["kind"], "food_id": done["food_id"],
                "product_id": done["product_id"], "reused": True}
    agent = ctx.services.get("research_agent")
    if agent is None:
        raise PermanentStepError("agent_not_configured", "research agent is not configured")
    job = assert_job_clean(job_input(i["dish"], i.get("portion"), i.get("region_key")))
    sid = _prior_ref(ctx)
    first, resume = None, False
    if sid:
        first = agent.reattach(sid)                 # paused turn waiting for our results, if the SDK exposes it
        resume = first is None
    else:
        sid = agent.start_session()
        ctx.set_external_ref(sid)                   # committed now: a restarted worker re-attaches
    tools = ResearchTools(ctx.conn, job, task_id=ctx.task_id, fetcher=ctx.services.get("page_fetcher"),
                          agent_version=getattr(agent, "agent_version", None))
    out = run_research(agent, sid, job, tools, max_rounds=_max_rounds(), first=first, resume=resume)
    return {**out, "session_id": sid}


def _publish(ctx) -> dict:
    if ctx.outputs["research"].get("outcome") not in ("accepted", "already_resolvable"):
        return {"upgraded": [], "watchers_notified": 0}
    return publish(ctx.conn, ctx.task_id, ctx.input["dish_norm"], emit=ctx.emit)


def _finish(inp: dict, out: dict) -> dict:
    r = out.get("research") or {}
    return {"dish": inp["dish"], "outcome": r.get("outcome"), "kind": r.get("kind"),
            "food_id": r.get("food_id"), "product_id": r.get("product_id"),
            "submissions": r.get("submissions", []), "upgraded": (out.get("publish") or {}).get("upgraded", [])}


register_task(TaskDef(
    kind=TaskKind.resolve_dish,
    steps=lambda inp: [StepDef("check", _check, key=lambda i: None),
                       StepDef("research", _research, key=lambda i: None),
                       StepDef("publish", _publish, key=lambda i: None)],
    finish=_finish, max_attempts=4))

register_task(TaskDef(
    kind=TaskKind.nightly_resolve,
    steps=lambda inp: [StepDef("enqueue", lambda ctx: nightly.enqueue(ctx.conn), key=lambda i: i.get("date"))],
    finish=lambda inp, out: out.get("enqueue") or {}, max_attempts=2))
