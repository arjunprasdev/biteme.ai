"""Sarvam Managed Agents for the background Nutrition research agent (ARCHITECTURE-v3.1 §11).

Creates `biteme-b0-spike-nutrition` with web_search (allowed_domains), todo + schedules, and four in-process
function tools (lookup_indb, map_ingredients, compute_nutrition, submit_food_record — stubs returning canned rows),
streams one research turn, records event types, tool calls, latency, citations and session retention, then
deletes the session and the agent (unless --keep). The job carries no user identifiers.

Optional Custom API check (the hosted runtime calls OUR HTTP endpoint): start
`python -m spikes.agent_tool_server --token T`, expose it (ngrok / cloudflared), then pass
`--custom-api-host <public host> --custom-api-token T`.

  cd backend && python -m spikes.managed_agents [--dry-run] [--keep] [--model sarvam-105b]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
from dataclasses import asdict, is_dataclass
from typing import Any

import httpx
from pydantic import BaseModel, Field

from spikes._common import OUT, Config, Report, SpikeError, cli, ma_src, now_ms, short

NAME = "managed_agents"
AGENT_NAME = "biteme-b0-spike-nutrition"
SRC = ma_src("_compose/agent.py (AgentSpec), _compose/tools.py, _compose/function_tool.py")
SRC_API = ma_src("_generated/models.py (CustomApiCreate), _generated/resources.py (POST /v2/custom-apis)")
ALLOWED_DOMAINS = ["fdc.nal.usda.gov", "nin.res.in", "vegrecipesofindia.com", "hebbarskitchen.com",
                   "indianhealthyrecipes.com", "archanaskitchen.com"]
INSTRUCTIONS = """You are BiteMe.ai's nutrition research agent. Input is JSON {dish, region, portion}.
Resolve the dish into a recipe the app can compute nutrition from:
1. Call lookup_indb for close reference recipes.
2. Use web_search (allowed sites only) for one or two recipe references; keep their URLs.
3. Draft one recipe per portion as raw-ingredient grams.
4. Call map_ingredients and use ONLY the returned ingredient ids.
5. Call compute_nutrition with the mapped ingredients. Never state nutrient numbers yourself.
6. Finish with submit_food_record, citing every web source URL.
You never receive, store or ask about any person; do not ask clarifying questions."""
NUMBER_CLAIM = re.compile(r"\b\d+(?:\.\d+)?\s*(?:kcal|calories|cal\b|g of protein|grams? of)", re.I)


class Ingredient(BaseModel):
    name: str = Field(description="Ingredient as written in the recipe draft, e.g. 'paneer'")
    grams_raw: float = Field(description="Raw grams for one portion")


class MappedIngredient(BaseModel):
    ingredient_id: str = Field(description="An ingredient_id returned by map_ingredients")
    grams_raw: float = Field(description="Raw grams for one portion")


def build_tools(log: list[dict[str, Any]], t0: list[float]) -> list[Any]:
    from sarvam_managed_agents import function_tool

    def record(name: str, args: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        log.append({"tool": name, "ms": round(now_ms() - t0[0]), "args": json.loads(json.dumps(args, default=str))})
        return result

    @function_tool
    def lookup_indb(name: str, region: str = "IN") -> dict:
        """Find candidate INDB reference recipes for a dish name.

        Args:
            name: Dish name, e.g. "paneer butter masala".
            region: Region key such as "IN-KA-Bengaluru".
        """
        return record("lookup_indb", {"name": name, "region": region}, {"candidates": [
            {"id": "indb:SPIKE-1", "name": name.title(), "score": 0.91, "servings": 4},
            {"id": "indb:SPIKE-2", "name": f"{name.title()} (restaurant style)", "score": 0.84, "servings": 4}]})

    @function_tool
    def map_ingredients(ingredients: list[Ingredient]) -> dict:
        """Map drafted recipe ingredients to food-table ingredient ids. Use only the ids returned here.

        Args:
            ingredients: The drafted ingredients with raw grams per portion.
        """
        rows = [{"name": i.name, "candidates": [{"ingredient_id": "ing:" + re.sub(r"\W+", "-", i.name.lower()).strip("-"),
                                                 "source": "indb", "score": 0.9}]} for i in ingredients]
        return record("map_ingredients", {"ingredients": [i.model_dump() for i in ingredients]},
                      {"mapped": rows, "unmapped": []})

    @function_tool
    def compute_nutrition(ingredients: list[MappedIngredient], servings: int = 1) -> dict:
        """Compute nutrition for one portion from mapped ingredients. Code computes every number.

        Args:
            ingredients: Mapped ingredient ids with raw grams per portion.
            servings: Number of portions the grams describe.
        """
        grams = sum(i.grams_raw for i in ingredients) / max(servings, 1)
        return record("compute_nutrition", {"ingredients": [i.model_dump() for i in ingredients], "servings": servings},
                      {"per_portion_grams": round(grams), "status": "computed", "provenance": "derived",
                       "note": "spike stub: real values come from the B2 resolver"})

    @function_tool
    def submit_food_record(dish: str, region: str, ingredients: list[MappedIngredient], sources: list[str]) -> dict:
        """Submit the finished recipe for verification and storage.

        Args:
            dish: Dish name.
            region: Region key.
            ingredients: Mapped ingredient ids with raw grams per portion.
            sources: Every web source URL used.
        """
        return record("submit_food_record", {"dish": dish, "region": region, "sources": sources,
                                             "ingredients": [i.model_dump() for i in ingredients]},
                      {"accepted": True, "checks": ["density_bounds", "name_ingredient_consistency"]})

    return [lookup_indb, map_ingredients, compute_nutrition, submit_food_record]


def build_spec(args: argparse.Namespace, tools: list[Any], *, custom_apis: list[str] | None = None) -> Any:
    from sarvam_managed_agents import AgentSpec, Limits, ModelSettings, WebSearchTool, schedules, todo

    return AgentSpec(
        name=AGENT_NAME, description="BiteMe.ai B0 spike: background nutrition research (no user data)",
        instructions=INSTRUCTIONS, model=args.model or None, model_settings=ModelSettings(temperature=0.2),
        tools=[WebSearchTool(filters={"allowed_domains": ALLOWED_DOMAINS}), todo(), schedules(), *tools],
        limits=Limits(max_tool_calls_per_turn=24), function_timeout=120,
        metadata={"app": "biteme", "phase": "b0-spike"}, custom_apis=custom_apis)


def plain(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", by_alias=True)
    return value


async def stream_turn(sarvam: Any, spec: Any, job: str) -> dict[str, Any]:
    from sarvam_managed_agents import RawResponseEvent, RunItemStreamEvent, TextDelta, ToolCalled

    t0 = now_ms()
    events: list[dict[str, Any]] = []
    first_text = None
    result = sarvam.agents.run(spec, job, stream=True)
    async for ev in result.stream_events():
        t = round(now_ms() - t0)
        entry: dict[str, Any] = {"t": t, "event": type(ev).__name__}
        data = getattr(ev, "data", None)
        if isinstance(ev, RawResponseEvent):
            entry["data"] = type(data).__name__
            if isinstance(data, TextDelta):
                first_text = first_text if first_text is not None else t
                continue
            if isinstance(data, ToolCalled):
                entry["tool"] = data.name
                entry["args"] = short(data.arguments, 200)
        elif isinstance(ev, RunItemStreamEvent):
            entry["name"] = ev.name
            entry["item"] = type(ev.item).__name__
        events.append(entry)
    return {"ms_total": round(now_ms() - t0), "ms_first_event": events[0]["t"] if events else None,
            "ms_first_text": first_text, "events": events, "output_text": result.output_text,
            "stop_reason": result.stop_reason, "usage": plain(result.usage), "citations": result.output_citations,
            "conversation_id": result.conversation_id}


async def run(cfg: Config, report: Report, args: argparse.Namespace) -> None:
    try:
        from sarvam_managed_agents import SarvamManagedAgents, __version__
    except ImportError as exc:
        raise SpikeError("pip install -r spikes/requirements.txt (sarvam-managed-agents)") from exc
    report.documented("Managed Agents SDK", "pip sarvam-managed-agents", __version__, SRC)
    report.documented("Managed Agents auth", "Authorization: Bearer <SARVAM_API_KEY>",
                      f"base URL {cfg.agents_base_url} (env SARVAM_MANAGED_AGENTS_BASE_URL)", ma_src("_sarvam_managed_agents.py"))
    report.documented("Agent definition", "AgentSpec(name slug, instructions, model, model_settings, tools, limits, "
                      "function_timeout, custom_apis, knowledge_bases, skills, …)",
                      "sarvam.agents.apply(spec) creates/updates + makes live; agents.run(spec, input, stream=True)", SRC)
    report.documented("Built-in tools", "tools=[WebSearchTool(filters={'allowed_domains': [...]}), todo(), …]",
                      "web_search · sandbox · code_mode · todo · schedules · clarify · subagents; listed = on; "
                      "web_search takes allowed_domains OR blocked_domains, never empty", ma_src("_compose/tools.py"))
    report.documented("Function tools (our code)", "@function_tool", "run IN OUR PROCESS: the hosted turn pauses, "
                      "the runner executes the function and posts the result; ≤32 functions, params ≤16 KiB each, "
                      "≤64 KiB total, results ≤64 KiB per post; function_timeout 10–3000 s (default 600)",
                      ma_src("_compose/function_tool.py, _compose/function_calls.py"))
    report.documented("Custom APIs (hosted runtime → our HTTP API)", "POST /v2/custom-apis {name ≤256, description "
                      "≤200, host ≤253, auth, enabledForChats}", "auth: {type: bearer, token} | {type: basic, username, "
                      "password} | {type: headers, headers[≤16]}; bind via AgentSpec(custom_apis=[name|id])", SRC_API)

    log: list[dict[str, Any]] = []
    t0 = [now_ms()]
    tools = build_tools(log, t0)
    spec = build_spec(args, tools)
    settings = spec.to_settings()
    report.raw["agent_settings"] = settings
    report.fact("Agent settings (offline render)", "AgentSpec.to_settings() keys", sorted(settings))
    report.fact("Function tool schemas", "generated from type hints",
                {t.name: sorted((t.parameters or {}).get("properties", {})) for t in tools})
    if args.dry_run:
        (OUT / "managed_agents_settings.json").parent.mkdir(parents=True, exist_ok=True)
        (OUT / "managed_agents_settings.json").write_text(json.dumps(settings, indent=2, default=str))
        return

    http = httpx.Client(verify=cfg.tls, timeout=httpx.Timeout(120, connect=15))
    sarvam = SarvamManagedAgents(api_key=cfg.api_key, base_url=cfg.agents_base_url, http_client=http)
    agent_id = None
    try:
        with report.step("models"):
            models = await asyncio.to_thread(sarvam.agents.models.list)
            ids = [getattr(m, "id", None) or plain(m) for m in getattr(models, "data", [])]
            report.raw["models"] = [plain(m) for m in getattr(models, "data", [])]
            report.fact("Agent models", "GET /v1/models", ids)
        with report.step("apply"):
            t = now_ms()
            applied = await asyncio.to_thread(sarvam.agents.apply, spec)
            agent_id = applied.agent_id
            report.fact("Agent apply", "sarvam.agents.apply(spec)",
                        f"{applied.action}, version {applied.version}, {round(now_ms() - t)} ms")
        job = json.dumps({"dish": args.dish, "region": "IN-KA-Bengaluru", "portion": "1 restaurant bowl (~250 g)"})
        with report.step("streamed turn"):
            t0[0] = now_ms()
            turn = await stream_turn(sarvam, spec, job)
            report.raw["turn"] = {**turn, "function_calls": log}
            tool_events = [e.get("tool") for e in turn["events"] if e.get("tool")]
            report.fact("Agent turn", "first event / first text / total",
                        f"{turn['ms_first_event']} / {turn['ms_first_text']} / {turn['ms_total']} ms; stop {turn['stop_reason']}")
            report.fact("Agent turn", "event types seen", sorted({e["event"] + ":" + str(e.get("data") or e.get("item"))
                                                                  for e in turn["events"]}))
            report.fact("Agent turn", "tools called (order)", tool_events or [c["tool"] for c in log])
            report.fact("Agent turn", "our function tools executed in-process",
                        [f"{c['tool']}@{c['ms']}ms" for c in log] or "none")
            report.fact("Agent turn", "web_search used / citations",
                        f"{any('search' in (n or '') for n in tool_events)}; {len(turn['citations'])} citations: "
                        f"{short([c.get('url') for c in turn['citations']], 200)}")
            claims = NUMBER_CLAIM.findall(turn["output_text"] or "")
            report.fact("Agent turn", "prompt contract: no nutrient numbers in agent text",
                        "ok" if not claims else f"VIOLATION: {claims[:5]}")
            report.fact("Agent turn", "usage", turn["usage"])
            await session_checks(sarvam, report, turn["conversation_id"], keep=args.keep)
        if args.custom_api_host:
            await custom_api_check(sarvam, report, args, tools)
    finally:
        if agent_id and not args.keep:
            with report.step("delete agent"):
                await asyncio.to_thread(sarvam.agents.delete, agent_id)
                report.fact("Cleanup", "sarvam.agents.delete(agent_id)", "deleted")
        sarvam.close()
        http.close()


async def session_checks(sarvam: Any, report: Report, conversation_id: str | None, *, keep: bool) -> None:
    if not conversation_id:
        report.unknown("Agent session", "conversation id", "the run returned none")
        return
    with report.step("session retention"):
        conv = plain(await asyncio.to_thread(sarvam.agents.sessions.get, conversation_id))
        report.raw["conversation"] = conv
        keys = sorted(conv) if isinstance(conv, dict) else []
        retention = {k: conv[k] for k in keys if re.search(r"expir|retent|ttl|delete", k, re.I)}
        report.fact("Agent session", "GET /v1/conversations/{id} fields", keys)
        if retention:
            report.fact("Agent session", "retention fields", retention)
        else:
            report.unknown("Agent session", "retention / expiry",
                           "no retention field on the conversation; not in the API spec — ask Sarvam (DPA)")
    if not keep:
        with report.step("session delete"):
            await asyncio.to_thread(sarvam.agents.sessions.delete, conversation_id)
            report.fact("Agent session", "DELETE /v1/conversations/{id}", "deleted (we can purge research sessions)")


async def custom_api_check(sarvam: Any, report: Report, args: argparse.Namespace, tools: list[Any]) -> None:
    token = args.custom_api_token or os.environ.get("SPIKE_AGENT_TOOL_TOKEN", "")
    if not token:
        raise SpikeError("--custom-api-token (or SPIKE_AGENT_TOOL_TOKEN) must match agent_tool_server --token")
    api_id = None
    log_file = OUT / "agent_tool_server.jsonl"
    before = log_file.read_text().count("\n") if log_file.exists() else 0
    try:
        with report.step("custom api register"):
            api = await asyncio.to_thread(sarvam.custom_apis.create, name="biteme-agent-tools-spike",
                                          description="BiteMe agent tools (B0 spike)", host=args.custom_api_host,
                                          auth={"type": "bearer", "token": token})
            api_id = api.id
            report.raw["custom_api"] = {k: v for k, v in plain(api).items() if "token" not in k.lower()}
            report.fact("Custom API", "POST /v2/custom-apis (bearer)", f"id {api.id}, authType {api.auth_type}")
        with report.step("custom api turn"):
            spec = build_spec(args, tools, custom_apis=["biteme-agent-tools-spike"])
            await asyncio.to_thread(sarvam.agents.apply, spec)
            turn = await stream_turn(sarvam, spec, "Use the biteme-agent-tools-spike API: POST "
                                     "/internal/agent-tools/lookup_indb with JSON {\"name\": \"masala dosa\", \"region\": "
                                     "\"IN\"} and report the candidate ids. Do nothing else.")
            report.raw["custom_api_turn"] = turn
            report.fact("Custom API", "tool names the agent used to call it",
                        sorted({e.get("tool") for e in turn["events"] if e.get("tool")}))
            lines = log_file.read_text().splitlines()[before:] if log_file.exists() else []
            report.raw["custom_api_requests"] = [json.loads(x) for x in lines]
            report.fact("Custom API", "requests received by agent_tool_server",
                        [{k: r.get(k) for k in ("method", "path", "bearer_ok", "body")} for r in map(json.loads, lines)]
                        or "none (is the tunnel up? see out/agent_tool_server.jsonl)")
            if turn.get("conversation_id") and not args.keep:
                await asyncio.to_thread(sarvam.agents.sessions.delete, turn["conversation_id"])
    finally:
        if api_id and not args.keep:
            await asyncio.to_thread(sarvam.custom_apis.delete, api_id)


def add_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--model", default="sarvam-105b", help="agent model id ('' = server default)")
    p.add_argument("--dish", default="paneer butter masala")
    p.add_argument("--keep", action="store_true", help="keep the agent, session and custom API for inspection")
    p.add_argument("--dry-run", action="store_true", help="build and validate the agent spec offline; no API calls")
    p.add_argument("--custom-api-host", help="public host of spikes.agent_tool_server, e.g. abc.ngrok-free.app")
    p.add_argument("--custom-api-token", help="bearer token shared with agent_tool_server (or SPIKE_AGENT_TOOL_TOKEN)")


if __name__ == "__main__":
    cli(NAME, run, add_args)
