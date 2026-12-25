"""Sarvam 105B chat completions (OpenAI-style), tool loop, and JSON helper."""
import json
from typing import Any, Callable

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.core.jsonutil import extract_json
from app.core.tracing import traced
from app.providers.client import get_client


@traced("llm")
def chat(messages: list[dict], *, model: str | None = None, tools: list[dict] | None = None,
         tool_choice: str | None = None, temperature: float = 0.3, max_tokens: int = 600,
         **extra: Any):
    """Returns the assistant message object (has .content and maybe .tool_calls)."""
    s = get_settings()
    kwargs: dict = {"model": model or s.llm_model_chat, "messages": messages,
                    "temperature": temperature, "max_tokens": max_tokens, **extra}
    if tools:
        kwargs["tools"] = tools
        if tool_choice:
            kwargs["tool_choice"] = tool_choice
    try:
        resp = get_client().chat.completions(**kwargs)
        msg = resp.choices[0].message
        # Gotcha: content can be None if reasoning used up the budget -> retry once, bigger budget.
        if msg.content is None and not getattr(msg, "tool_calls", None):
            kwargs["max_tokens"] = max_tokens * 3
            msg = get_client().chat.completions(**kwargs).choices[0].message
        return msg
    except Exception as e:  # noqa: BLE001
        raise ProviderError("llm", str(e)) from e


def chat_text(system: str, user: str, **kw) -> str:
    msg = chat([{"role": "system", "content": system}, {"role": "user", "content": user}], **kw)
    return (msg.content or "").strip()


def chat_json(system: str, user: str, **kw):
    """Prompt-based JSON (works everywhere). Retries once with a stricter instruction."""
    system = system + "\nReply with valid JSON only. No prose, no markdown."
    text = chat_text(system, user, **kw)
    try:
        return extract_json(text)
    except (ValueError, json.JSONDecodeError):
        text = chat_text(system, user + "\n\nReturn ONLY the JSON.", temperature=0, **kw)
        return extract_json(text)


def tool(name: str, description: str, properties: dict, required: list[str] | None = None) -> dict:
    """Helper to declare an OpenAI-format function tool."""
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required or []}}}


def run_tool_loop(messages: list[dict], tools: list[dict],
                  impls: dict[str, Callable[..., Any]], *, max_steps: int = 4,
                  model: str | None = None) -> tuple[str, list[dict]]:
    """Let the model call our Python functions until it produces a final answer."""
    msgs = list(messages)
    for _ in range(max_steps):
        msg = chat(msgs, tools=tools, tool_choice="auto", model=model)
        calls = getattr(msg, "tool_calls", None) or []
        if not calls:
            return (msg.content or "").strip(), msgs
        msgs.append({"role": "assistant", "content": msg.content or "", "tool_calls": [
            {"id": c.id, "type": "function",
             "function": {"name": c.function.name, "arguments": c.function.arguments}}
            for c in calls]})
        for c in calls:
            fn = impls.get(c.function.name)
            try:
                args = json.loads(c.function.arguments or "{}")
                result = fn(**args) if fn else {"error": f"unknown tool {c.function.name}"}
            except Exception as e:  # noqa: BLE001
                result = {"error": str(e)}
            msgs.append({"role": "tool", "tool_call_id": c.id,
                         "content": json.dumps(result, ensure_ascii=False, default=str)})
    final = chat(msgs, model=model)  # force an answer without tools
    return (final.content or "").strip(), msgs
