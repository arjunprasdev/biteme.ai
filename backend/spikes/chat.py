"""Chat Completions on sarvam-105b and sarvam-105b-conversations: model ids and context, streaming TTFT and
tokens/s, tool calling (parallel or not, plus the tool-result round trip) and structured output.

  cd backend && python -m spikes.chat [--runs 3] [--models sarvam-105b,sarvam-105b-conversations]
"""
from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from typing import Any

import httpx

from spikes._common import (
    Config,
    Report,
    SpikeError,
    call,
    check_blocked,
    cli,
    fmt_ms,
    http_client,
    now_ms,
    sdk_src,
    short,
    summarize,
    validate_schema,
)

NAME = "chat"
CHAT_PATH = "/v2/chat/completions"
SRC = sdk_src("chat/client.py (completions_v2)")
SYSTEM = ("You are BiteMe.ai's orchestrator. Never state nutrient numbers from memory: call the tools, which compute "
          "them. When several independent facts are needed, call the tools in parallel.")

TOOLS: list[dict[str, Any]] = [
    {"type": "function", "function": {
        "name": "get_day", "description": "Today's intake totals and remaining targets for the signed-in user.",
        "parameters": {"type": "object", "properties": {
            "date": {"type": "string", "description": "Local date YYYY-MM-DD; leave out for today"}}}}},
    {"type": "function", "function": {
        "name": "resolve_nutrition", "description": "Nutrition for a dish and portion, computed by code from the food database.",
        "parameters": {"type": "object", "properties": {
            "dish": {"type": "string"}, "portion": {"type": "string", "description": "e.g. '2 pieces', '1 bowl'"}},
            "required": ["dish", "portion"]}}},
    {"type": "function", "function": {
        "name": "recommend_meals", "description": "Goal-aware meal combos for a meal slot.",
        "parameters": {"type": "object", "properties": {
            "slot": {"type": "string", "enum": ["breakfast", "lunch", "snack", "dinner"]},
            "anchor": {"type": "string", "description": "Dish the user named, if any"}},
            "required": ["slot"]}}},
]
TOOL_RESULTS = {
    "get_day": {"consumed": {"protein_g": 42}, "targets": {"protein_g": 90}, "remaining": {"protein_g": 48}},
    "resolve_nutrition": {"dish": "idli with sambar", "portion": "2 idli + 1 bowl sambar", "protein_g": 9.6,
                          "kcal": 290, "provenance": "indb"},
    "recommend_meals": {"items": [{"name": "Dal + rice + salad"}]},
}
PARALLEL_PROMPT = "How much protein have I had today, and how much protein is in 2 idli with sambar?"
TEXT_PROMPT = "Suggest one high-protein vegetarian dinner combo for tonight in three short lines."

COMBO_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["combo_name", "components", "reasons"],
    "properties": {
        "combo_name": {"type": "string"},
        "components": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["name", "role"],
            "properties": {"name": {"type": "string"}, "role": {
                "type": "string", "enum": ["main", "carb_base", "side", "accompaniment", "beverage", "dessert"]}}}},
        "reasons": {"type": "array", "items": {"type": "string"}},
    },
}


def merge_tool_call_deltas(calls: dict[int, dict[str, Any]], deltas: list[dict[str, Any]]) -> None:
    """Assemble OpenAI-style streamed tool calls; fragments of one call share an `index`."""
    for d in deltas:
        idx = d.get("index")
        if idx is None:  # some servers omit index: a new id starts a new call
            idx = len(calls) if d.get("id") and all(c["id"] != d["id"] for c in calls.values()) else max(calls, default=0)
        call_ = calls.setdefault(idx, {"id": None, "name": "", "arguments": ""})
        call_["id"] = d.get("id") or call_["id"]
        fn = d.get("function") or {}
        if fn.get("name") and fn["name"] != call_["name"]:
            call_["name"] += fn["name"]
        if fn.get("arguments"):
            call_["arguments"] += fn["arguments"]


async def stream_chat(client: httpx.AsyncClient, body: dict[str, Any],
                      on_content: Callable[[float, str], None] | None = None) -> dict[str, Any]:
    """POST a streamed completion; return timings (ms from request start) and the assembled output.
    `on_content(ms, text_so_far)` is called after every content delta."""
    body = {**body, "stream": True, "stream_options": {"include_usage": True}}
    t0 = now_ms()
    first: dict[str, float] = {}
    content: list[str] = []
    reasoning: list[str] = []
    calls: dict[int, dict[str, Any]] = {}
    usage: dict[str, Any] | None = None
    finish = None
    chunks = 0
    async with client.stream("POST", CHAT_PATH, json=body) as r:
        if r.status_code >= 400:
            text = (await r.aread()).decode(errors="replace")
            check_blocked(r.status_code, r.headers.get("content-type", ""), text)
            raise SpikeError(f"HTTP {r.status_code}: {short(text)}")
        async for line in r.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            t = now_ms() - t0
            first.setdefault("byte", t)
            chunk = json.loads(data)
            chunks += 1
            usage = chunk.get("usage") or usage
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    first.setdefault("content", t)
                    content.append(delta["content"])
                    if on_content:
                        on_content(t, "".join(content))
                if delta.get("reasoning_content"):
                    first.setdefault("reasoning", t)
                    reasoning.append(delta["reasoning_content"])
                if delta.get("tool_calls"):
                    first.setdefault("tool_call", t)
                    merge_tool_call_deltas(calls, delta["tool_calls"])
                finish = choice.get("finish_reason") or finish
    total = now_ms() - t0
    first_token = min((first[k] for k in ("content", "reasoning", "tool_call") if k in first), default=None)
    out_tokens = (usage or {}).get("completion_tokens")
    tps = None
    if out_tokens and first_token is not None and total - first_token > 50:
        tps = round(out_tokens / ((total - first_token) / 1000), 1)
    return {"ms_total": round(total, 1), "ms_first_token": first_token and round(first_token, 1),
            "ms_first_content": first.get("content") and round(first["content"], 1),
            "ms_first_tool_call": first.get("tool_call") and round(first["tool_call"], 1),
            "tokens_per_s": tps, "usage": usage, "finish_reason": finish, "chunks": chunks,
            "content": "".join(content), "reasoning_chars": len("".join(reasoning)),
            "tool_calls": [calls[k] for k in sorted(calls)]}


def base_body(model: str, messages: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"model": model, "messages": messages, "max_tokens": 700, "temperature": 0.2, **extra}
    if model == "sarvam-105b" and "reasoning_effort" not in extra:
        body["reasoning_effort"] = None  # live path runs with reasoning off
    return body


async def list_models(client: httpx.AsyncClient, report: Report, wanted: list[str]) -> None:
    res = await call(client, "GET", "/v2/models")
    data = (res.body or {}).get("data") if isinstance(res.body, dict) else res.body
    ids = sorted({m.get("id") for m in data or [] if isinstance(m, dict) and m.get("id")})
    report.raw["models"] = {"status": res.status, "ids": ids}
    report.fact("Model catalogue", "GET /v2/models", ids or f"HTTP {res.status}", status="measured" if ids else "failed")
    for model in wanted:
        detail = await call(client, "GET", f"/v2/models/{model}")
        report.raw.setdefault("model_detail", {})[model] = {"status": detail.status, "body": detail.body}
        ctx = None
        if isinstance(detail.body, dict):
            ctx = next((v for k, v in detail.body.items() if "context" in k.lower() and isinstance(v, int)), None)
        report.fact(f"Chat model {model}", "context window (tokens)", ctx or f"not in /v2/models/{model} response",
                    status="measured" if ctx else "unknown")


async def run(cfg: Config, report: Report, args: argparse.Namespace) -> None:
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    report.documented("Chat endpoint", f"POST {CHAT_PATH} (OpenAI-compatible)", "also serves gemma4, glm, deepseek…", SRC)
    report.documented("Chat model ids", "model", "sarvam-105b (128K ctx) · sarvam-105b-conversations (32K ctx)",
                      sdk_src("chat/client.py (completions)"))
    report.documented("Reasoning", "reasoning_effort", "105b: on by default, null = off; -conversations: always off", SRC)
    report.documented("Prompt-cache routing", "session_affinity", "same opaque id on every turn of a conversation", SRC)
    async with http_client(cfg) as client:
        with report.step("models"):
            await list_models(client, report, models)
        for model in models:
            await probe_model(client, report, model, args.runs)
        with report.step("v1 endpoint"):
            res = await call(client, "POST", "/v1/chat/completions", json=base_body(
                models[-1], [{"role": "user", "content": "Say OK."}], max_tokens=20))
            report.fact("Legacy endpoint", "POST /v1/chat/completions", f"HTTP {res.status}",
                        note="the backend provider uses /v2/chat/completions")


async def probe_model(client: httpx.AsyncClient, report: Report, model: str, runs: int) -> None:
    raw = report.raw.setdefault(model, {})
    with report.step(f"{model}: streaming text"):
        samples = [await stream_chat(client, base_body(model, [{"role": "user", "content": TEXT_PROMPT}]))
                   for _ in range(runs)]
        raw["text_runs"] = samples
        ttft = summarize([s["ms_first_token"] for s in samples])
        tps = summarize([s["tokens_per_s"] for s in samples if s["tokens_per_s"]])
        report.fact(f"{model} streaming", "TTFT (first token)", fmt_ms(ttft))
        report.fact(f"{model} streaming", "output tokens/s", f"p50 {tps.get('p50', 'n/a')} (n={tps['n']})",
                    status="measured" if tps["n"] else "unknown",
                    note="" if tps["n"] else "no usage chunk with stream_options.include_usage")
        report.fact(f"{model} streaming", "total latency (~3 lines)", fmt_ms(summarize([s["ms_total"] for s in samples])))
    if model == "sarvam-105b":
        with report.step(f"{model}: reasoning low"):
            s = await stream_chat(client, base_body(model, [{"role": "user", "content": TEXT_PROMPT}],
                                                    reasoning_effort="low", max_tokens=1500))
            raw["reasoning_low"] = s
            report.fact(f"{model} reasoning_effort=low", "first visible content / total (ms)",
                        f"{s['ms_first_content']} / {s['ms_total']} ({s['reasoning_chars']} reasoning chars)")

    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": PARALLEL_PROMPT}]
    with report.step(f"{model}: tool calling (parallel)"):
        s = await stream_chat(client, base_body(model, messages, tools=TOOLS, tool_choice="auto",
                                                parallel_tool_calls=True))
        raw["tools_parallel"] = s
        names = [c["name"] for c in s["tool_calls"]]
        bad_args = [c["name"] for c in s["tool_calls"] if not _is_json(c["arguments"])]
        report.fact(f"{model} tool calling", "tools + parallel_tool_calls=true (streamed)",
                    f"{len(names)} call(s) in one turn: {names}; first tool delta {s['ms_first_tool_call']} ms"
                    + (f"; invalid JSON args: {bad_args}" if bad_args else ""))
        if s["tool_calls"]:
            await tool_round_trip(client, report, model, messages, s["tool_calls"])
    with report.step(f"{model}: parallel_tool_calls=false"):
        s = await stream_chat(client, base_body(model, messages, tools=TOOLS, parallel_tool_calls=False))
        raw["tools_serial"] = s
        report.fact(f"{model} tool calling", "parallel_tool_calls=false",
                    f"{len(s['tool_calls'])} call(s): {[c['name'] for c in s['tool_calls']]}")
    with report.step(f"{model}: structured output"):
        fmt = {"type": "json_schema", "json_schema": {"name": "meal_combo", "strict": True, "schema": COMBO_SCHEMA}}
        s = await stream_chat(client, base_body(model, [
            {"role": "system", "content": "Draft one meal combo. Components only; never state nutrient numbers."},
            {"role": "user", "content": "Dinner for a vegetarian who wants more protein."}], response_format=fmt))
        raw["structured"] = s
        verdict = _schema_verdict(s["content"], COMBO_SCHEMA)
        report.fact(f"{model} structured output", "response_format json_schema strict (streamed)",
                    f"{verdict}; {s['ms_total']} ms")
    with report.step(f"{model}: json_object"):
        res = await call(client, "POST", CHAT_PATH, json=base_body(model, [
            {"role": "system", "content": 'Return JSON {"high_protein": true|false}.'},
            {"role": "user", "content": "Is dal tadka high in protein?"}], response_format={"type": "json_object"}))
        content = ((res.body or {}).get("choices") or [{}])[0].get("message", {}).get("content") if res.ok else None
        report.fact(f"{model} structured output", "response_format json_object",
                    f"HTTP {res.status}; valid JSON: {_is_json(content or '')}; {res.ms} ms")


async def tool_round_trip(client: httpx.AsyncClient, report: Report, model: str, messages: list[dict[str, Any]],
                          calls: list[dict[str, Any]]) -> None:
    assistant = {"role": "assistant", "content": None, "tool_calls": [
        {"id": c["id"] or f"call_{i}", "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
        for i, c in enumerate(calls)]}
    results = [{"role": "tool", "tool_call_id": tc["id"], "content": json.dumps(TOOL_RESULTS.get(tc["function"]["name"], {}))}
               for tc in assistant["tool_calls"]]
    s = await stream_chat(client, base_body(model, [*messages, assistant, *results], tools=TOOLS))
    report.raw[model]["tools_round_trip"] = s
    used = any(token in s["content"] for token in ("9.6", "48", "42"))
    report.fact(f"{model} tool calling", "tool results → final answer (streamed)",
                f"TTFT {s['ms_first_content']} ms, total {s['ms_total']} ms; uses tool numbers: {used}")


def _is_json(text: str) -> bool:
    try:
        json.loads(text)
        return True
    except (TypeError, ValueError):
        return False


def _schema_verdict(text: str, schema: dict[str, Any]) -> str:
    try:
        value = json.loads(text)
    except ValueError:
        return f"invalid JSON: {short(text, 80)}"
    errors = validate_schema(value, schema)
    return "valid + matches schema" if not errors else f"valid JSON, schema errors: {errors[:3]}"


def add_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--models", default="sarvam-105b,sarvam-105b-conversations")
    p.add_argument("--runs", type=int, default=3, help="streaming text runs per model (TTFT / tokens/s)")


if __name__ == "__main__":
    cli(NAME, run, add_args)
