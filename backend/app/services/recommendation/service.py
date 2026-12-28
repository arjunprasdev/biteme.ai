"""Persist a ranked result, attach a follow-up reminder, and present the shared Envelope."""
from __future__ import annotations

from app.db.repos import Repos
from app.domain.models import Candidate, Envelope, RecoKind
from app.services.habit.context import UserContext
from app.services.recommendation.engine import GOAL_WORD, RankInput, rank
from app.services.reminders.planner import schedule_followup

DISCLAIMER_EST = "Some values are AI estimates (marked ≈). Restaurant portions vary."
DISCLAIMER_MED = "Not medical advice — follow your clinician's plan for medical conditions."


def rank_input(ctx: UserContext, mode: str) -> RankInput:
    return RankInput(goal_type=ctx.goal_type, diet_pref=ctx.profile.get("diet_pref") or "veg",
                     allergies=ctx.profile.get("allergies") or [], avoided_foods=ctx.profile.get("avoided_foods") or [], targets=ctx.targets,
                     meal_budget_kcal=ctx.meal_budget_kcal, slot=ctx.slot, nudges=ctx.nudges, mode=mode)


def summary_for(ctx: UserContext, kind: str) -> str:
    left = max(0, round(ctx.remaining["kcal"]))
    parts = [f"You have about {left} kcal left today; aiming for ~{round(ctx.meal_budget_kcal)} at {ctx.slot}."]
    focus = [i["text"] for i in ctx.insights if i.get("nudge")][:1]
    if focus:
        parts.append("Factoring in: " + focus[0][0].lower() + focus[0][1:])
    elif ctx.goal_type:
        parts.append(f"Ranked for your {GOAL_WORD.get(ctx.goal_type, 'health')} goal.")
    return " ".join(parts)


async def recommend_and_persist(repos: Repos, ctx: UserContext, *, kind: RecoKind, candidates: list[Candidate],
                                input_: dict, headline: str, scan_id: str | None = None,
                                schedule: bool = True) -> Envelope:
    tiers, excluded = rank(candidates, rank_input(ctx, kind))
    flat = [it.model_dump() for t in ("best", "better", "good") for it in tiers[t]]
    sid, ids = await repos.recos.create_session(ctx.user_id, kind=kind, slot=ctx.slot, input_=input_,
                                                context=ctx.snapshot(), language=ctx.language, scan_id=scan_id,
                                                items=flat)
    i = 0
    for t in ("best", "better", "good"):
        for it in tiers[t]:
            it.id = ids[i]
            i += 1
    disclaimers = []
    if any(it.provenance == "estimate" for t in tiers.values() for it in t):
        disclaimers.append(DISCLAIMER_EST)
    if ctx.profile.get("conditions"):
        disclaimers.append(DISCLAIMER_MED)
    env = Envelope(kind=kind, session_id=sid, headline=headline, summary=summary_for(ctx, kind), tiers=tiers,
                   excluded=excluded,
                   context={"remaining": ctx.remaining, "meal_budget_kcal": ctx.meal_budget_kcal, "slot": ctx.slot,
                            "goal_type": ctx.goal_type, "nudges": ctx.nudges,
                            "habit_confidence": ctx.habit_stats.get("confidence", "cold")},
                   disclaimers=disclaimers)
    if schedule and flat:
        rem = await schedule_followup(repos, ctx, session_id=sid, kind=kind,
                                      top_names=[it["name"] for it in flat[:3]])
        if rem:
            env.followup = {"reminder_id": rem["id"], "due_at": rem["due_at"]}
    await repos.users.add_event(ctx.user_id, "reco_shown", {"session_id": sid, "kind": kind, "n": len(flat)})
    await repos.recos.save_envelope(sid, env.model_dump(mode="json"))
    return env
