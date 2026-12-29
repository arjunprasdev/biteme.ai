"""B0 · s01 — Chat Completions v2: streaming latency, tool calling, structured output.

Models: sarvam-105b, sarvam-105b-conversations (POST /v2/chat/completions, OpenAI-compatible).
Doc: https://docs.sarvam.ai/api/token-factory/chat-completions

Run:  python s01_chat.py [--runs 3]
"""
from __future__ import annotations

import argparse
import json
import time

from _common import SpikeResult, client, pct, trim

DOC = "https://docs.sarvam.ai/api/token-factory/chat-completions"
MODELS = ["sarvam-105b", "sarvam-105b-conversations"]

TOOLS = [
    {"type": "function", "function": {
        "name": "get_day", "description": "Get the user's calories and macros eaten on a date.",
        "parameters": {"type": "object", "properties": {"date": {"type": "string", "description": "YYYY-MM-DD"}},
                       "required": ["date"]}}},
    {"type": "function", "function": {
        "name": "recommend_meals", "description": "Recommend meal combos for a slot, optionally anchored on a named dish.",
        "parameters": {"type": "object", "properties": {
            "slot": {"type": "string", "enum": ["breakfast", "lunch", "snack", "dinner"]},
            "anchor": {"type": "string", "description": "Dish the user explicitly asked for, if any"}},
            "required": ["slot"]}}},
]

RECIPE_SCHEMA = {
    "name": "recipe_draft", "strict": True,
    "schema": {"type": "object", "additionalProperties": False, "required": ["dish", "servings", "ingredients"],
               "properties": {
                   "dish": {"type": "string"}, "servings": {"type": "number"},
                   "ingredients": {"type": "array", "items": {
                       "type": "object", "additionalProperties": False, "required": ["name", "grams"],
                       "properties": {"name": {"type": "string"}, "grams": {"type": "number"}}}}}},
}


def stream_once(c, model: str, prompt: str) -> dict:
    body = {"model": model, "stream": True, "max_tokens": 300,
            "messages": [{"role": "user", "content": prompt}]}
    if model == "sarvam-105b":
        body["reasoning_effort"] = None          # live-path setting: reasoning off for latency
    t0 = time.perf_counter()
    ttft = None
    chunks = 0
    text = []
    usage = None
    with c.stream("POST", "/v2/chat/completions", json=body) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            evt = json.loads(data)
            usage = evt.get("usage") or usage
            for ch in evt.get("choices", []):
                delta = (ch.get("delta") or {}).get("content")
                if delta:
                    if ttft is None:
                        ttft = (time.perf_counter() - t0) * 1000
                    chunks += 1
                    text.append(delta)
    total = (time.perf_counter() - t0) * 1000
    out_tokens = (usage or {}).get("completion_tokens")
    gen_ms = total - (ttft or total)
    tps = round(out_tokens / (gen_ms / 1000), 1) if out_tokens and gen_ms > 0 else None
    return {"ttft_ms": ttft, "total_ms": total, "chunks": chunks, "out_tokens": out_tokens, "tok_per_s": tps,
            "text": "".join(text)[:300]}


def tool_call(c, model: str) -> dict:
    body = {"model": model, "tools": TOOLS, "tool_choice": "auto", "max_tokens": 400,
            "messages": [
                {"role": "system", "content": "You are BiteMe.ai. Use tools. Today is 2026-12-28."},
                {"role": "user", "content": "How much did I eat today, and suggest dinner — I really want teriyaki noodles."}]}
    if model == "sarvam-105b":
        body["reasoning_effort"] = "low"
    t0 = time.perf_counter()
    r = c.post("/v2/chat/completions", json=body)
    ms = (time.perf_counter() - t0) * 1000
    r.raise_for_status()
    msg = r.json()["choices"][0]["message"]
    calls = msg.get("tool_calls") or []
    return {"ms": ms, "n_calls": len(calls), "names": [x["function"]["name"] for x in calls],
            "args": [x["function"]["arguments"] for x in calls]}


def structured(c, model: str) -> dict:
    body = {"model": model, "max_tokens": 600,
            "response_format": {"type": "json_schema", "json_schema": RECIPE_SCHEMA},
            "messages": [{"role": "user", "content": "Draft a typical home recipe for paneer butter masala, 2 servings, ingredients in grams."}]}
    if model == "sarvam-105b":
        body["reasoning_effort"] = "low"
    t0 = time.perf_counter()
    r = c.post("/v2/chat/completions", json=body)
    ms = (time.perf_counter() - t0) * 1000
    r.raise_for_status()
    content = r.json()["choices"][0]["message"].get("content") or ""
    try:
        parsed = json.loads(content)
        ok = isinstance(parsed.get("ingredients"), list) and all("grams" in i for i in parsed["ingredients"])
    except Exception:
        parsed, ok = None, False
    return {"ms": ms, "valid": ok, "sample": trim(parsed or content, 800)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    args = ap.parse_args()
    res = SpikeResult("s01_chat")
    res.fact("chat", "endpoint", "POST /v2/chat/completions", DOC, measured=False)
    res.fact("chat", "context sarvam-105b / -conversations", "128K / 32K", DOC, measured=False)
    with client() as c:
        for model in MODELS:
            print(f"\n== {model}")
            ttfts, tpss = [], []
            for i in range(args.runs):
                try:
                    s = stream_once(c, model, "In two short sentences, suggest a light South Indian dinner.")
                    ttfts.append(s["ttft_ms"] or 0)
                    if s["tok_per_s"]:
                        tpss.append(s["tok_per_s"])
                    res.raw.setdefault(f"{model}.stream", []).append(s)
                except Exception as e:
                    res.error(f"{model} stream run {i}", e)
            res.fact(model, "stream TTFT p50 ms", pct(ttfts, 50), DOC)
            res.fact(model, "stream TTFT max ms", round(max(ttfts), 1) if ttfts else None, DOC)
            res.fact(model, "tokens/s p50", pct(tpss, 50), DOC)
            try:
                t = tool_call(c, model)
                res.raw[f"{model}.tools"] = t
                res.fact(model, "tool calling works", t["n_calls"] > 0, DOC, note=f"{t['names']} in {t['ms']:.0f} ms")
                res.fact(model, "parallel tool calls in one message", t["n_calls"] > 1, DOC)
            except Exception as e:
                res.error(f"{model} tool_call", e)
            try:
                s = structured(c, model)
                res.raw[f"{model}.structured"] = s
                res.fact(model, "json_schema structured output valid", s["valid"], DOC, note=f"{s['ms']:.0f} ms")
            except Exception as e:
                res.error(f"{model} structured", e)
    res.save()


if __name__ == "__main__":
    main()
