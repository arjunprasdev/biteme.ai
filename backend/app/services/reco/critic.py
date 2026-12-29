"""Verifier critic (B4): sarvam-105b with structured output, called ONLY for items carrying R4 soft flags.

Input per item: {index, title, flags[], nutrition}. Output (json_schema, strict):
    {"decisions": [{"index": int, "action": "keep"|"drop", "note": str}]}
The verifier ignores notes containing digits and never lets the critic drop the anchor; numbers are never
changed. Any failure (timeout, circuit open, bad JSON) → rules-only result.
"""
from __future__ import annotations

import json
from typing import Callable

from app.providers.sarvam_chat import PLAN_MODEL, ChatModel

SCHEMA = {"name": "reco_critic", "strict": True, "schema": {
    "type": "object", "additionalProperties": False, "required": ["decisions"],
    "properties": {"decisions": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["index", "action", "note"],
        "properties": {"index": {"type": "integer"}, "action": {"type": "string", "enum": ["keep", "drop"]},
                       "note": {"type": "string"}}}}}}}

PROMPT = """You review meal-combo recommendations whose nutrition looked unusual to automatic checks.
For each item decide `keep` (plausible for this dish/portion) or `drop` (very likely a data error).
`note`: at most 15 words, a practical caution for the user, WITHOUT any numbers. Do not recompute values."""


def make_critic(chat: ChatModel, model: str = PLAN_MODEL) -> Callable[[list[dict]], list[dict]]:
    def critic(items: list[dict]) -> list[dict]:
        r = chat.complete(model=model, max_tokens=300, temperature=0,
                          response_format={"type": "json_schema", "json_schema": SCHEMA},
                          messages=[{"role": "system", "content": PROMPT},
                                    {"role": "user", "content": json.dumps(items, ensure_ascii=False)}])
        data = json.loads(r.content)
        return [d for d in data.get("decisions", []) if isinstance(d, dict)]
    return critic
