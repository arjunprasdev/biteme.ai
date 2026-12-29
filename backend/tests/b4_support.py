"""B4 test helpers: scripted fake chat model + committed demo-catalog seeding for multi-connection tests."""
from __future__ import annotations

import json
import threading
import uuid

import psycopg
from psycopg.types.json import Jsonb

from app.providers.resilience import ProviderError
from app.providers.sarvam_chat import ChatResult, ToolCall


class FakeChat:
    """Each script entry: str (final text, streamed in 2 chunks) | list[(tool, args)] (parallel tool calls)
    | Exception (raised). `calls` records every request (model, messages, tools)."""

    def __init__(self, script=None, default=None):
        self.script = list(script or [])
        self.default = default
        self.calls: list[dict] = []
        self.lock = threading.Lock()

    def complete(self, *, model, messages, tools=None, on_delta=None, max_tokens=600, response_format=None,
                 temperature=None):
        with self.lock:
            self.calls.append({"model": model, "messages": json.loads(json.dumps(messages, default=str)),
                               "tools": [t["function"]["name"] for t in tools or []],
                               "response_format": response_format})
            step = self.script.pop(0) if self.script else self.default
        if isinstance(step, Exception):
            raise step
        if callable(step):
            step = step(messages)
        if isinstance(step, list):
            n = len(self.calls)
            tcs = [ToolCall(id=f"c{n}_{i}", name=t, arguments=a, raw_arguments=json.dumps(a))
                   for i, (t, a) in enumerate(step)]
            return ChatResult("", tcs, {"prompt_tokens": 100, "completion_tokens": 10}, model, 5.0, None, "tool_calls")
        text = str(step if step is not None else "ok")
        if on_delta:
            mid = max(1, len(text) // 2)
            on_delta(text[:mid])
            on_delta(text[mid:])
        return ChatResult(text, [], {"prompt_tokens": 100, "completion_tokens": 20}, model, 5.0, 2.0, "stop")


def provider_down(*a, **k):
    return ProviderError("sarvam_chat", "HTTP 503")


def seed_catalog_committed(dsn: str) -> dict:
    from evals.catalog_fixture import seed_catalog
    from scripts.seed_rules import seed
    with psycopg.connect(dsn) as c:
        had_rules = c.execute("select count(*) from public.nutrition_rules").fetchone()[0] > 0
        had_tpl = c.execute("select count(*) from public.meal_templates").fetchone()[0] > 0
        seed(c)
        seed_catalog(c)
        c.commit()
    return {"had_rules": had_rules, "had_tpl": had_tpl}


def unseed_catalog(dsn: str, state: dict) -> None:
    with psycopg.connect(dsn) as c:
        c.execute("delete from public.foods where source = 'demo'")
        if not state["had_rules"]:
            c.execute("delete from public.nutrition_rules")
        if not state["had_tpl"]:
            c.execute("delete from public.meal_templates")
        c.commit()


def set_profile(dsn: str, uid, *, diet="veg", allergies=(), region_state="KA", targets=None) -> None:
    with psycopg.connect(dsn) as c:
        c.execute("update public.profiles set diet_pref = %s, allergies = %s, region_state = %s where user_id = %s",
                  (diet, list(allergies), region_state, uid))
        c.execute("insert into public.goals (user_id, type, targets) values (%s, 'lose_weight', %s)",
                  (uid, Jsonb(targets or {"kcal": 1900, "protein_g": 80, "carbs_g": 230, "fat_g": 60})))
        c.commit()


def new_key() -> str:
    return uuid.uuid4().hex
