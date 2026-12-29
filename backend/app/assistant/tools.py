"""Tool layer (v3.1 §2.3/§2.4) — a thin, typed wrapper over the B3 Action Registry.

Every tool IS an action: `ActionTool.run` calls `ActionExecutor.execute(channel='assistant'|'voice')`, so the UI,
voice and the assistant share one handler, one risk policy, one action_log and one undo. Nothing is
re-implemented here.

* Idempotency: writes use the key `asst:<task_id>:<call_id>`; a re-run step (crash, retry) replays the
  action_log row instead of writing twice.
* Each call runs on its own connection and commits its own transaction (executor contract: caller owns
  the txn) — this is what makes parallel tool calls inside one model step safe.
* Guard (§2.6 "guard on every tool call"): unknown / deferred / internal tools are refused; ui_only tools
  only emit UI intents; `confirm_write` is NEVER confirmed by the model — the tool returns
  `needs_confirmation` and the turn parks in `waiting_user` until the user confirms (resume input).
  Diet/allergen hard filters are enforced inside the recommendation service + verifier (R3), not here.
* Timeout: per-tool budget; on expiry a typed `timeout` result is returned (the DB call may still finish —
  for writes that is safe because a later replay with the same key returns the stored result).
"""
from __future__ import annotations

import contextvars

import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutTimeout
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.core import obs
from app.actions.executor import ActionExecutor
from app.actions.registry import REGISTRY, ActionError, NeedsConfirmation

Risk = Literal["read", "reversible_write", "confirm_write"]

# v3.1 §2.4 catalogue (agent-facing internal tools are excluded: they run inside the resolve_dish worker).
CATALOGUE: dict[str, list[str]] = {
    "recommendation": ["recommend_meals", "make_it_fit", "compare", "what_if"],
    "nutrition": ["resolve_nutrition", "explain_dish"],
    "menu": ["start_menu_review", "verify_menu"],
    "intake": ["draft_log", "confirm_log", "delete_meal", "get_day"],
    "followups": ["list_followups", "answer_followup", "dismiss_followup", "choose_dish"],
    "memory": ["recall", "my_patterns", "remember_preference"],
    "profile": ["get_profile", "update_goal", "set_quiet_hours", "set_location"],
    # irreversible (confirm_write): the model may propose them; only the user's explicit confirm executes them
    "data": ["delete_history", "delete_account_data", "forget_preference"],
    "app": ["navigate", "open_camera", "undo"],
}
INTERNAL_AGENT_TOOLS = frozenset({"lookup_indb", "lookup_usda", "map_ingredients", "compute_nutrition",
                                  "submit_food_record"})

DESCRIPTIONS: dict[str, str] = {
    "recommend_meals": "Recommend goal-fitting MEAL COMBOS. context=home (cook/eat at home) or restaurant (needs a "
                       "scanned menu: constraints.scan_id). Put a dish the user explicitly named in `anchor`.",
    "make_it_fit": "Show how a named dish can fit today's remaining budget (portion/side changes).",
    "compare": "Compare two dishes for the user's goal.",
    "what_if": "What today's totals would be if the user ate these items.",
    "resolve_nutrition": "Calories/macros of one dish with sources. Never state numbers yourself — call this.",
    "explain_dish": "What a dish is and its main ingredients.",
    "start_menu_review": "Start reading a restaurant menu from uploaded image paths or pasted text.",
    "verify_menu": "Submit the user's corrections to a reviewed menu.",
    "draft_log": "Draft a meal log from what the user says they ate (they confirm before it is saved).",
    "confirm_log": "Save a drafted meal log (draft_id from the draft card).",
    "delete_meal": "Delete a logged meal (undoable).",
    "get_day": "Calories/macros eaten and left for a day (default today).",
    "list_followups": "Pending meal follow-ups.",
    "answer_followup": "Answer a follow-up with what the user actually ate.",
    "dismiss_followup": "Dismiss a follow-up.",
    "choose_dish": "Record that the user picked a recommended item (not a meal log).",
    "get_profile": "The user's profile, goal and targets.",
    "update_goal": "Change the goal type or targets.",
    "set_quiet_hours": "Set reminder quiet hours (HH:MM start and end).",
    "navigate": "Open an app screen: today, cook, eat_out, garden, voice, profile, history.",
    "open_camera": "Open the camera (menu or meal photo).",
    "undo": "Undo the user's last action (or a given action_id).",
    "recall": "What the user ate in the past / at a place.",
    "my_patterns": "The user's eating patterns.",
    "remember_preference": "Store a lasting stated preference, dislike, allergy or diet.",
    "forget_preference": "Forget a stored preference.",
    "set_location": "Set the user's city/region for local recommendations.",
    "delete_history": "Permanently delete the user's meal history (optionally before a date). Needs user confirmation.",
    "delete_account_data": "Permanently delete all of the user's data. Needs user confirmation.",
}

TIMEOUT_MS: dict[str, int] = {"recommend_meals": 6000, "make_it_fit": 4000, "compare": 4000, "what_if": 3000,
                              "resolve_nutrition": 4000, "explain_dish": 4000, "draft_log": 8000,
                              "start_menu_review": 3000}
DEFAULT_TIMEOUT_MS = 2500


class ToolOutput(BaseModel):
    """Typed envelope of a tool result; numbers live in `data` exactly as the action computed them."""
    model_config = ConfigDict(extra="allow")
    ok: bool
    data: dict[str, Any] | None = None


@dataclass
class ToolContext:
    user_id: UUID
    task_id: UUID | None
    step_no: int
    call_id: str
    factory: Any                                    # ConnFactory
    executor: ActionExecutor
    locale: str = "en-IN"
    memory: dict[str, Any] = field(default_factory=dict)   # read view: working + stated facts
    deadline: float | None = None                   # time.monotonic() deadline for the whole turn
    confirmed: bool = False                         # set only from an explicit user confirmation (resume)
    channel: str = "assistant"                      # B7: 'voice' for voice turns (action_log.channel, meal source)


@dataclass
class ToolResult:
    tool: str
    call_id: str
    ok: bool
    data: dict | None = None
    error: dict | None = None
    needs_confirmation: dict | None = None
    cards: list[dict] = field(default_factory=list)
    ui: list[dict] = field(default_factory=list)
    action_id: str | None = None
    latency_ms: float = 0.0

    def to_json(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v not in (None, [], {})} | {"ok": self.ok}

    def for_model(self, limit: int = 3500) -> str:
        """Compact JSON the model sees (cards trimmed to the fields needed to phrase a reply)."""
        import json
        if self.needs_confirmation:
            body: Any = {"needs_confirmation": self.needs_confirmation["prompt"]}
        elif not self.ok:
            body = {"error": self.error}
        else:
            body = _slim(self.data or {})
        s = json.dumps(body, default=str, ensure_ascii=False)
        return s if len(s) <= limit else s[:limit] + "…"


def _slim(d: Any, depth: int = 0) -> Any:
    drop = {"sources", "range", "provenance_chain", "context", "verifier", "components_nutrition"}
    if isinstance(d, dict):
        return {k: _slim(v, depth + 1) for k, v in d.items() if k not in drop and v not in (None, [], {})}
    if isinstance(d, list):
        return [_slim(x, depth + 1) for x in d[:8]]
    return d


class Tool(Protocol):
    name: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    risk: Risk
    idempotent: bool
    timeout_ms: int

    def run(self, ctx: ToolContext, args: dict) -> ToolResult: ...


_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="tool")


class ActionTool:
    output_model = ToolOutput
    idempotent = True                       # reads are pure; writes replay via the idempotency key

    def __init__(self, name: str):
        d = REGISTRY[name]
        self.name, self.input_model, self.risk = name, d.args_model, d.risk.value
        self.ui_only = d.spec.ui_only
        self.timeout_ms = TIMEOUT_MS.get(name, DEFAULT_TIMEOUT_MS)

    def _call(self, ctx: ToolContext, args: dict) -> dict:
        key = f"asst:{ctx.task_id}:{ctx.call_id}" if self.risk != "read" else None
        with ctx.factory() as c:
            out = ctx.executor.execute(c, user_id=ctx.user_id, name=self.name, args=args, idempotency_key=key,
                                       channel=ctx.channel, confirmed=ctx.confirmed, task_id=ctx.task_id)
            c.commit()
            return out

    def _scoped_call(self, ctx: ToolContext, args: dict) -> dict:
        """B9: runs in the tool pool with the caller's trace context + `tool=<action>` so provider usage inside
        the action (resolver, reco critic, Doc AI…) is attributed to this tool in ai_usage and logs."""
        with obs.scope(tool=self.name):
            return self._call(ctx, args)

    def run(self, ctx: ToolContext, args: dict) -> ToolResult:
        t0 = time.perf_counter()
        budget = self.timeout_ms / 1000
        if ctx.deadline is not None:
            budget = max(0.2, min(budget, ctx.deadline - time.monotonic()))
        res = ToolResult(self.name, ctx.call_id, ok=False)
        try:
            out = _pool.submit(contextvars.copy_context().run, self._scoped_call, ctx, args).result(timeout=budget)
            res.ok, res.data, res.action_id = True, out.get("result") or {}, out.get("action_id")
            res.cards, res.ui = extract_cards(out), extract_ui(out)
        except FutTimeout:
            res.error = {"code": "timeout", "message": f"{self.name} took longer than {budget:.1f}s",
                         "retryable": True}
        except NeedsConfirmation as e:
            res.needs_confirmation = {"prompt": e.message if hasattr(e, "message") else str(e),
                                      "action": self.name, "args": e.details.get("args") if e.details else args}
        except ActionError as e:
            res.error = {"code": e.code, "message": str(e), "status": e.status, "retryable": False,
                         **({"details": e.details} if e.details else {})}
        except ValueError as e:
            res.error = {"code": "invalid", "message": str(e), "retryable": False}
        res.latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        return res


def extract_cards(out: dict) -> list[dict]:
    r = out.get("result") or {}
    cards = []
    if isinstance(r.get("card"), dict) and r["card"].get("card"):
        cards.append(r["card"])
    for c in r.get("cards") or []:
        if isinstance(c, dict) and c.get("card"):
            cards.append(c)
    fit = r.get("adjusted") or r.get("original")                       # make_it_fit → reco_item card
    if isinstance(fit, dict) and fit.get("card"):
        cards.append(fit)
    for it in r.get("items") or []:                                     # compare → one source chip per dish
        if isinstance(it, dict) and isinstance(it.get("card"), dict) and it["card"].get("card"):
            cards.append(it["card"])
    if out.get("undo"):
        cards.append(out["undo"])
    return cards


def extract_ui(out: dict) -> list[dict]:
    ui = (out.get("result") or {}).get("ui")
    return [ui] if isinstance(ui, dict) else []


def available(name: str) -> bool:
    d = REGISTRY.get(name)
    return d is not None and d.implemented and name not in INTERNAL_AGENT_TOOLS


def get_tool(name: str) -> ActionTool | None:
    """Guard: only catalogue tools that are implemented today. Deferred (B8/B9) tools are hidden."""
    if name not in {n for ns in CATALOGUE.values() for n in ns} or not available(name):
        return None
    return ActionTool(name)


def tool_names() -> list[str]:
    return [n for ns in CATALOGUE.values() for n in ns if available(n)]


def _strip_titles(schema: Any) -> Any:
    if isinstance(schema, dict):
        return {k: _strip_titles(v) for k, v in schema.items() if k != "title"}
    if isinstance(schema, list):
        return [_strip_titles(x) for x in schema]
    return schema


def openai_tools(names: list[str] | None = None) -> list[dict]:
    """OpenAI-compatible `tools` for Sarvam chat v2 (from `tool_schemas()`'s pydantic models)."""
    out = []
    for n in names or tool_names():
        t = get_tool(n)
        if t is None:
            continue
        params = _strip_titles(t.input_model.model_json_schema())
        params.setdefault("properties", {})
        out.append({"type": "function", "function": {
            "name": n, "description": f"[{t.risk}] " + DESCRIPTIONS.get(n, n.replace("_", " ")),
            "parameters": params}})
    return out
