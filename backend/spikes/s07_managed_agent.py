"""B0 · s07 — Managed Agents: builtin web_search with allowed_domains + one FUNCTION TOOL answered locally.

Key documented behaviour (changes ARCHITECTURE-v3.1 §11.3 — see HANDOFF-B0 "Deviations"):
  * Function tools run in OUR process. The turn pauses (status requires_action); a streamed turn ends with a
    `data-function-call-request` event listing calls {toolCallId, name, arguments} plus requestId/expiresAt.
    We run every call and submit all results once; the reply then continues.
  * Sarvam never calls our HTTP API for function tools → no public /internal/agent-tools endpoint is needed.
  * `function_timeout_seconds` bounds how long Sarvam waits for results.
Docs: https://docs.sarvam.ai/managed-agents/features/function-tools
      https://docs.sarvam.ai/managed-agents/features/built-in-tools
      https://docs.sarvam.ai/managed-agents/features/streaming-and-events

Agent create/version/deploy use the documented REST bodies (via the SDK's `request()` passthrough).
Streaming + result submission use the SDK; method names that are not documented on the pages above are
discovered by introspection and written to results/s07_managed_agent.json (`sdk_surface`) for B6.

Run:  pip install sarvam-managed-agents && python s07_managed_agent.py [--keep]
"""
from __future__ import annotations

import argparse
import json
import time
import uuid

from _common import SpikeResult, trim

DOC_FN = "https://docs.sarvam.ai/managed-agents/features/function-tools"
DOC_BT = "https://docs.sarvam.ai/managed-agents/features/built-in-tools"
DOC_ST = "https://docs.sarvam.ai/managed-agents/features/streaming-and-events"

FUNCTIONS = [{
    "name": "lookup_indb",
    "description": "Find Indian Nutrient Databank recipes or ingredients matching a name. Returns candidate ids and scores.",
    "parameters": {"type": "object", "properties": {
        "name": {"type": "string", "description": "Dish or ingredient name"},
        "region": {"type": "string", "description": "Region key such as IN-KA-Bengaluru"}},
        "required": ["name"]},
}]
INSTRUCTIONS = ("You are the BiteMe.ai nutrition research agent. Always call lookup_indb first. "
                "Never state nutrient numbers yourself. Cite every web page you use with its URL.")
ALLOWED_DOMAINS = ["github.com", "fdc.nal.usda.gov"]   # spike only; B6 syncs from trusted_domains


def local_lookup_indb(args: dict) -> dict:
    """Stub: B6 replaces with food_graph_repo. Deterministic so the spike is repeatable."""
    return {"query": args.get("name"), "candidates": [
        {"food_id": 101, "name": "Bisibelebath", "source": "indb", "score": 0.91},
        {"food_id": 102, "name": "Sambar rice", "source": "indb", "score": 0.74}]}


def sdk_surface(obj, depth=0, seen=None) -> dict:
    seen = seen or set()
    if depth > 2 or id(obj) in seen:
        return {}
    seen.add(id(obj))
    out = {}
    for n in dir(obj):
        if n.startswith("_"):
            continue
        try:
            v = getattr(obj, n)
        except Exception:
            continue
        out[n] = sdk_surface(v, depth + 1, seen) if not callable(v) and hasattr(v, "__dict__") else "callable" if callable(v) else type(v).__name__
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true", help="keep the agent (default: delete at the end)")
    args = ap.parse_args()
    res = SpikeResult("s07_managed_agent")
    res.fact("managed-agents", "base URL", "https://chat.sarvamclaw.sarvam.ai", DOC_FN, measured=False)
    res.fact("managed-agents", "function tools execute", "in our process; results submitted back", DOC_FN, measured=False)
    try:
        from sarvam_managed_agents import SarvamManagedAgents
    except ImportError:
        res.error("import", "pip install sarvam-managed-agents"); res.save(); return

    sarvam = SarvamManagedAgents()
    agent_id = None
    try:
        body = {"name": f"biteme-b0-spike-{uuid.uuid4().hex[:6]}", "instructions": INSTRUCTIONS,
                "settings": {"version": 1,
                             "builtin_tools": {"web_search": {"allowed_domains": ALLOWED_DOMAINS},
                                               "sandbox": False, "code_mode": False, "todo": True,
                                               "schedules": False, "clarify": False, "subagents": False},
                             "functions": FUNCTIONS, "function_timeout_seconds": 120}}
        t0 = time.perf_counter()
        created = sarvam.request("POST", "/v2/agents", json=body)
        created = created if isinstance(created, dict) else getattr(created, "json", lambda: created)()
        agent_id = created.get("id")
        sarvam.request("POST", f"/v2/agents/{agent_id}/versions", json={"note": "b0 spike"})
        sarvam.request("POST", f"/v2/agents/{agent_id}/deploy", json={})
        res.fact("managed-agents", "create+version+deploy ms", round((time.perf_counter() - t0) * 1000), DOC_FN)

        agent = sarvam.agents.get(agent_id)
        session = agent.sessions.create()
        res.raw["sdk_surface"] = {"agent": sdk_surface(agent), "session": sdk_surface(session)}
        session_id = getattr(session, "id", None)
        res.fact("managed-agents", "session id stored as ai_task_steps.external_ref", bool(session_id), DOC_ST)

        prompt = json.dumps({"dish": "bisi bele bath", "portion": "1 plate", "region_key": "IN-KA-Bengaluru"})
        events, t_first_text, fn_req = [], None, None
        t0 = time.perf_counter()
        with session.turns.stream(input=prompt) as stream:
            for ev in stream:
                ev = _ev(ev)
                events.append(ev)
                if ev.get("type") == "text-delta" and t_first_text is None:
                    t_first_text = time.perf_counter()
                if ev.get("type") == "data-function-call-request":
                    fn_req = ev
        res.raw["events_turn1_types"] = [e.get("type") for e in events]
        res.raw["function_call_request"] = trim(fn_req, 2000)
        res.fact("managed-agents", "function call requested", fn_req is not None, DOC_FN,
                 note=f"{len(events)} events in {(time.perf_counter() - t0):.1f}s")

        if fn_req:
            data = fn_req.get("data") or fn_req
            calls = data.get("calls") or []
            results = []
            for call in calls:
                a = call.get("arguments")
                a = json.loads(a) if isinstance(a, str) else (a or {})
                results.append({"toolCallId": call.get("toolCallId"), "output": json.dumps(local_lookup_indb(a))})
            submit = (getattr(session, "submit_tool_results", None)
                      or getattr(getattr(session, "turns", None), "submit_tool_results", None))
            if submit is None:
                res.error("submit", "submit_tool_results not found on SDK session — see raw.sdk_surface")
            else:
                t1 = time.perf_counter()
                out = submit(request_id=data.get("requestId"), results=results)   # kwarg names: confirm in sdk_surface
                if hasattr(out, "__enter__"):
                    with out as s2:
                        cont = [_ev(e) for e in s2]
                elif hasattr(out, "__iter__") and not isinstance(out, (dict, str, bytes)):
                    cont = [_ev(e) for e in out]
                else:
                    cont = [_ev(out)]
                res.raw["events_turn2_types"] = [e.get("type") for e in cont]
                text = "".join(e.get("delta", "") for e in cont if e.get("type") == "text-delta")
                res.raw["final_text"] = text[:2000]
                res.fact("managed-agents", "continuation after results s", round(time.perf_counter() - t1, 1), DOC_FN)
                res.fact("managed-agents", "web citations present", "http" in text, DOC_BT,
                         note="allowed_domains respected? inspect raw.final_text")
        if t_first_text:
            res.fact("managed-agents", "first text-delta s", round(t_first_text - t0, 1), DOC_ST)
        res.fact("managed-agents", "session retention", "UNKNOWN — check Data retention settings", DOC_ST,
                 measured=False)
    except Exception as e:
        res.error("managed agent flow", e)
    finally:
        if agent_id and not args.keep:
            try:
                sarvam.request("DELETE", f"/v2/agents/{agent_id}")
            except Exception as e:
                res.error("cleanup", e)
    res.save()


def _ev(ev) -> dict:
    return ev if isinstance(ev, dict) else getattr(ev, "__dict__", None) or {"repr": repr(ev)}


if __name__ == "__main__":
    main()
