"""Worker side of the hosted harness (B6): stream the agent turn, answer function-call requests locally,
submit results, continue — until the turn ends without a request or the round budget is used up.

Model text is never stored or shown (it may contain numbers); only tool results drive outcomes.
"""
from __future__ import annotations

import json
from typing import Iterator

from app.providers.resilience import ProviderError
from app.services.research.tools import ResearchTools

FN_REQUEST = "data-function-call-request"


def _request(ev: dict) -> dict | None:
    if ev.get("type") != FN_REQUEST:
        return None
    data = ev.get("data") if isinstance(ev.get("data"), dict) else ev
    return data


def run_research(agent, session_id: str, job: dict, tools: ResearchTools, *, max_rounds: int = 12,
                 first: Iterator[dict] | None = None, resume: bool = False) -> dict:
    """`first`: events of a re-attached paused turn (crash recovery), else a new turn is started. `resume`
    tells the agent the job is being continued (same session keeps its history)."""
    text = json.dumps({**job, "continue": True} if resume else job)
    events = first if first is not None else agent.stream_turn(session_id, text)
    rounds, ended = 0, "turn_end"
    while True:
        req = None
        for ev in events:
            if ev.get("type") == "error":
                raise ProviderError("sarvam_managed_agent", str(ev.get("data") or ev)[:300])
            req = _request(ev) or req
        if req is None:
            break
        rounds += 1
        if rounds > max_rounds:
            ended = "round_limit"
            break
        results = [tools.call(c.get("name"), c.get("arguments"), c.get("toolCallId")) for c in req.get("calls") or []]
        events = agent.submit_tool_results(session_id, req.get("requestId"), results)
    outcome = "accepted" if tools.accepted is not None else ("rejected" if tools.submissions else "no_record")
    return {"outcome": outcome, "ended": ended, "rounds": rounds, "trace": tools.trace,
            "submissions": tools.submissions,
            "kind": tools.accepted.kind if tools.accepted else None,
            "food_id": tools.accepted.food_id if tools.accepted else None,
            "product_id": tools.accepted.product_id if tools.accepted else None}
