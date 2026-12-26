"""Sarvam 105B chat completions + JSON helper."""
import json

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.core.jsonutil import extract_json
from app.core.tracing import traced
from app.providers.client import get_client


@traced("llm")
def chat(messages: list[dict], *, model: str | None = None, temperature: float = 0.3,
         max_tokens: int = 700, **extra):
    s = get_settings()
    kw = {"model": model or s.llm_model_chat, "messages": messages,
          "temperature": temperature, "max_tokens": max_tokens, **extra}
    try:
        msg = get_client().chat.completions(**kw).choices[0].message
        if msg.content is None and not getattr(msg, "tool_calls", None):
            kw["max_tokens"] = max_tokens * 3  # reasoning consumed the budget
            msg = get_client().chat.completions(**kw).choices[0].message
        return msg
    except Exception as e:  # noqa: BLE001
        raise ProviderError("llm", str(e)) from e


def chat_text(system: str, user: str, **kw) -> str:
    return (chat([{"role": "system", "content": system},
                  {"role": "user", "content": user}], **kw).content or "").strip()


def chat_json(system: str, user: str, **kw):
    system += "\nReply with valid JSON only. No prose, no markdown."
    text = chat_text(system, user, **kw)
    try:
        return extract_json(text)
    except (ValueError, json.JSONDecodeError):
        kw["temperature"] = 0
        return extract_json(chat_text(system, user + "\n\nReturn ONLY the JSON.", **kw))
