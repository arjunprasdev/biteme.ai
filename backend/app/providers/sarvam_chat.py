"""Sarvam Chat Completions v2 (OpenAI-compatible, `POST /v2/chat/completions`) — B4.

Contract (CONTRACTS §3, B0 s01): models `sarvam-105b-conversations` (live turns) and `sarvam-105b`
(planning, verifier critic). Live calls on sarvam-105b set `reasoning_effort: null` (reasoning is on by
default and billed). Streaming = SSE `data:` lines, `[DONE]` terminator; tool calls arrive as OpenAI-style
`delta.tool_calls[i]` fragments and are assembled here.

The `ChatModel` protocol is what the orchestrator and critic depend on; tests inject a fake.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

import httpx

from app.providers.resilience import ProviderError, guarded

TURN_MODEL = os.environ.get("BITEME_TURN_MODEL", "sarvam-105b-conversations")
PLAN_MODEL = os.environ.get("BITEME_PLAN_MODEL", "sarvam-105b")


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    raw_arguments: str = ""

    def to_message(self) -> dict:
        return {"id": self.id, "type": "function",
                "function": {"name": self.name, "arguments": self.raw_arguments or json.dumps(self.arguments)}}


@dataclass
class ChatResult:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    model: str = ""
    latency_ms: float = 0.0
    ttft_ms: float | None = None
    finish_reason: str | None = None


class ChatModel(Protocol):
    def complete(self, *, model: str, messages: list[dict], tools: list[dict] | None = None,
                 on_delta: Callable[[str], None] | None = None, max_tokens: int = 600,
                 response_format: dict | None = None, temperature: float | None = None) -> ChatResult: ...


def _parse_args(raw: str) -> dict:
    if not raw:
        return {}
    try:
        v = json.loads(raw)
        return v if isinstance(v, dict) else {"_value": v}
    except json.JSONDecodeError:
        return {"_unparsed": raw}


class SarvamChat:
    def __init__(self, api_key: str | None = None, base: str | None = None, timeout: float = 20.0):
        self.key = api_key or os.environ["SARVAM_API_KEY"]
        self.base = (base or os.environ.get("SARVAM_API_BASE", "https://api.sarvam.ai")).rstrip("/")
        self.http = httpx.Client(timeout=timeout, headers={"api-subscription-key": self.key})

    def _body(self, model, messages, tools, stream, max_tokens, response_format, temperature) -> dict:
        b: dict[str, Any] = {"model": model, "messages": messages, "stream": stream, "max_tokens": max_tokens}
        if model == "sarvam-105b":
            b["reasoning_effort"] = None          # live path: reasoning off (B0 decision 6)
        if tools:
            b["tools"], b["tool_choice"] = tools, "auto"
        if response_format:
            b["response_format"] = response_format
        if temperature is not None:
            b["temperature"] = temperature
        return b

    def _stream(self, body: dict, on_delta) -> ChatResult:
        t0 = time.perf_counter()
        ttft, text, usage, finish = None, [], {}, None
        calls: dict[int, dict] = {}
        with self.http.stream("POST", f"{self.base}/v2/chat/completions", json=body) as r:
            if r.status_code >= 400:
                r.read()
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
                    finish = ch.get("finish_reason") or finish
                    d = ch.get("delta") or {}
                    if d.get("content"):
                        if ttft is None:
                            ttft = (time.perf_counter() - t0) * 1000
                        text.append(d["content"])
                        if on_delta:
                            on_delta(d["content"])
                    for tc in d.get("tool_calls") or []:
                        slot = calls.setdefault(tc.get("index", len(calls)), {"id": "", "name": "", "args": ""})
                        slot["id"] = tc.get("id") or slot["id"]
                        fn = tc.get("function") or {}
                        slot["name"] = fn.get("name") or slot["name"]
                        slot["args"] += fn.get("arguments") or ""
        tcs = [ToolCall(id=v["id"] or f"call_{i}", name=v["name"], arguments=_parse_args(v["args"]),
                        raw_arguments=v["args"]) for i, v in sorted(calls.items())]
        return ChatResult("".join(text), tcs, usage, body["model"], (time.perf_counter() - t0) * 1000, ttft, finish)

    def _once(self, body: dict) -> ChatResult:
        t0 = time.perf_counter()
        r = self.http.post(f"{self.base}/v2/chat/completions", json=body)
        r.raise_for_status()
        j = r.json()
        ch = j["choices"][0]
        msg = ch.get("message") or {}
        tcs = [ToolCall(id=t.get("id") or f"call_{i}", name=t["function"]["name"],
                        arguments=_parse_args(t["function"].get("arguments") or ""),
                        raw_arguments=t["function"].get("arguments") or "")
               for i, t in enumerate(msg.get("tool_calls") or [])]
        ms = (time.perf_counter() - t0) * 1000
        return ChatResult(msg.get("content") or "", tcs, j.get("usage") or {}, body["model"], ms, None,
                          ch.get("finish_reason"))

    def complete(self, *, model: str, messages: list[dict], tools: list[dict] | None = None,
                 on_delta: Callable[[str], None] | None = None, max_tokens: int = 600,
                 response_format: dict | None = None, temperature: float | None = None) -> ChatResult:
        stream = on_delta is not None
        body = self._body(model, messages, tools, stream, max_tokens, response_format, temperature)
        try:
            return guarded("sarvam_chat", self._stream if stream else self._once, body,
                           *([on_delta] if stream else []))
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429 or e.response.status_code >= 500:
                raise ProviderError("sarvam_chat", f"HTTP {e.response.status_code}") from e
            raise


def default_chat() -> ChatModel | None:
    """A real client when SARVAM_API_KEY is set; None otherwise (assistant degrades to router-only)."""
    return SarvamChat() if os.environ.get("SARVAM_API_KEY") else None
