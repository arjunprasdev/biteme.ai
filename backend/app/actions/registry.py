"""Action Registry (B3): one typed action layer for UI buttons, voice and the assistant.

Risk, args list and inverse description come from `app.domain.contracts.ACTIONS` (single source of
truth) — the decorator refuses names that are not in the contract and the args model must declare
exactly the contract's arg names (checked by tests/test_b3_contracts.py).

    @action("delete_meal", DeleteMealArgs, label=lambda a, r: "Deleted meal")
    def delete_meal(ctx, args) -> ActionResult: ...

    @inverse("delete_meal")
    def _undo_delete_meal(ctx, payload: dict, log_row: dict) -> dict: ...
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict

from app.domain.contracts import ACTIONS_BY_NAME, ActionSpec
from app.domain.vocab import ActionChannel, ActionRisk


class ActionArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(ActionArgs):
    pass


@dataclass
class ActionResult:
    result: dict[str, Any]
    undo_payload: dict[str, Any] | None = None     # required for reversible writes that changed something
    label: str | None = None                       # undo toast text, e.g. "Logged lunch"


class ActionError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, message: str, *, code: str | None = None, status: int | None = None,
                 details: Any = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status:
            self.status = status
        self.details = details

    def to_dict(self) -> dict:
        d = {"code": self.code, "message": self.message}
        if self.details is not None:
            d["details"] = self.details
        return d


class NotFound(ActionError):
    status, code = 404, "not_found"


class Conflict(ActionError):
    status, code = 409, "conflict"


class NeedsConfirmation(ActionError):
    status, code = 409, "needs_confirmation"


class NotImplementedYet(ActionError):
    status, code = 501, "not_implemented"


@dataclass
class ActionContext:
    conn: Any
    user_id: Any
    channel: str = ActionChannel.ui.value
    action_id: Any = None                          # action_log id (writes only)
    idempotency_key: str | None = None             # also passed to reads (start_menu_review dedupes tasks)
    prefer_async: bool = False                     # B4: `Prefer: respond-async` → long reads return a task
    services: dict[str, Any] = field(default_factory=dict)
    task_id: Any = None                            # B6: calling task (assistant turn) — watches value upgrades

    def now(self) -> datetime:
        return datetime.now(timezone.utc)


Handler = Callable[[ActionContext, Any], ActionResult]
Inverse = Callable[[ActionContext, dict, dict], dict]


@dataclass
class ActionDef:
    spec: ActionSpec
    args_model: type[BaseModel]
    handler: Handler
    inverse: Inverse | None = None
    implemented: bool = True
    phase: str | None = None                       # for not-yet-implemented actions: owning phase
    confirm_prompt: Callable[[Any], str] | None = None

    @property
    def name(self) -> str:
        return self.spec.name

    @property
    def risk(self) -> ActionRisk:
        return ActionRisk(self.spec.risk)


REGISTRY: dict[str, ActionDef] = {}


def action(name: str, args_model: type[BaseModel] = NoArgs, *, confirm_prompt: Callable[[Any], str] | None = None):
    spec = ACTIONS_BY_NAME.get(name)
    if spec is None:
        raise KeyError(f"action '{name}' is not in CONTRACTS §4.4 (app.domain.contracts.ACTIONS)")

    def deco(fn: Handler) -> Handler:
        if name in REGISTRY and REGISTRY[name].implemented:
            raise ValueError(f"action '{name}' registered twice")
        REGISTRY[name] = ActionDef(spec=spec, args_model=args_model, handler=fn, confirm_prompt=confirm_prompt)
        return fn
    return deco


def inverse(name: str):
    def deco(fn: Inverse) -> Inverse:
        d = REGISTRY[name]
        if d.risk != ActionRisk.reversible_write:
            raise ValueError(f"'{name}' is {d.risk}; only reversible writes have inverses")
        d.inverse = fn
        return fn
    return deco


def deferred(name: str, args_model: type[BaseModel], phase: str) -> None:
    """Registered with typed args (so tool schemas exist now) but answers 501 until `phase` lands."""
    spec = ACTIONS_BY_NAME[name]

    def _h(ctx, args):
        raise NotImplementedYet(f"'{name}' arrives in phase {phase}", details={"phase": phase})
    REGISTRY.setdefault(name, ActionDef(spec=spec, args_model=args_model, handler=_h, implemented=False,
                                        phase=phase))


def tool_schemas(include_ui_only: bool = True) -> list[dict]:
    """JSON-schema tool list for the assistant/voice router (B4 consumes this)."""
    out = []
    for d in REGISTRY.values():
        if d.spec.ui_only and not include_ui_only:
            continue
        out.append({"name": d.name, "risk": d.risk.value, "implemented": d.implemented,
                    "ui_only": d.spec.ui_only, "parameters": d.args_model.model_json_schema()})
    return sorted(out, key=lambda x: x["name"])
