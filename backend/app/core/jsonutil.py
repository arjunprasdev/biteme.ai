import json
import re


def to_plain(obj):
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if isinstance(obj, dict):
        return {k: to_plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_plain(v) for v in obj]
    return obj


def extract_json(text: str):
    """First JSON object/array in an LLM reply (handles ```json fences and prose)."""
    if not text:
        raise ValueError("empty LLM reply")
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1)
    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not starts:
        raise ValueError("no JSON in reply")
    s = min(starts)
    e = text.rfind("}" if text[s] == "{" else "]")
    return json.loads(text[s:e + 1])
