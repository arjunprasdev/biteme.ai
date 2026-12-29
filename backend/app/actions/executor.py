"""Action execution + undo (B3). The caller owns the transaction: on any exception it rolls back, which
also removes the action_log row — a retry with the same Idempotency-Key then runs normally.

Write path (one transaction):
    action_log.record (unique user+key) -> handler (state change + outbox rows) -> action_log.complete
Replay: same key + same action + same args -> stored result, no side effects (`replayed: true`).
Same key with a different action or args -> 409 idempotency_conflict.
"""
from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from pydantic import ValidationError

from app.actions.registry import (REGISTRY, ActionContext, ActionDef, ActionError, Conflict, NeedsConfirmation,
                                  NotFound, NotImplementedYet)
from app.db.repos.action_log import ActionLogRepo
from app.domain.vocab import ActionChannel, ActionRisk


def _canon(x: Any) -> str:
    return json.dumps(x, sort_keys=True, separators=(",", ":"), default=str)


def _undo_card(row: dict, label: str | None) -> dict | None:
    if not row.get("undo_payload") or not row.get("undo_expires_at"):
        return None
    return {"card": "undo", "action_id": str(row["id"]), "label": label or row["action"].replace("_", " "),
            "expires_at": row["undo_expires_at"].isoformat()}


class ActionExecutor:
    def __init__(self, services: dict[str, Any] | None = None, undo_seconds: int = 30):
        self.services = services if services is not None else {}
        self.undo_seconds = undo_seconds

    def get(self, name: str) -> ActionDef:
        d = REGISTRY.get(name)
        if d is None:
            raise NotFound(f"unknown action '{name}'", code="unknown_action")
        return d

    def execute(self, conn, *, user_id: UUID, name: str, args: dict | None, idempotency_key: str | None,
                channel: str = "ui", confirmed: bool = False, task_id: UUID | None = None,
                prefer_async: bool = False) -> dict:
        d = self.get(name)
        ch = ActionChannel(channel).value
        try:
            parsed = d.args_model.model_validate(args or {})
        except ValidationError as e:
            raise ActionError("invalid arguments", code="invalid_args", status=422,
                              details=json.loads(e.json(include_url=False))) from None
        if not d.implemented:
            raise NotImplementedYet(f"'{d.name}' arrives in phase {d.phase}", details={"phase": d.phase})
        ctx = ActionContext(conn=conn, user_id=user_id, channel=ch, services=self.services,
                            idempotency_key=idempotency_key, prefer_async=prefer_async, task_id=task_id)
        base = {"name": d.name, "risk": d.risk.value}

        if d.risk == ActionRisk.read:
            res = d.handler(ctx, parsed)
            return {**base, "action_id": None, "result": res.result, "undo": None, "replayed": False}

        if d.risk == ActionRisk.confirm_write and not confirmed:
            prompt = d.confirm_prompt(parsed) if d.confirm_prompt else f"Confirm {d.name.replace('_', ' ')}?"
            raise NeedsConfirmation(prompt, details={"action": d.name, "args": parsed.model_dump(mode="json")})
        if not idempotency_key or len(idempotency_key) > 200:
            raise ActionError("Idempotency-Key header (1-200 chars) is required for writes",
                              code="idempotency_key_required")

        args_json = parsed.model_dump(mode="json")
        log = ActionLogRepo(conn)
        row, created = log.record(user_id=user_id, action=d.name, risk=d.risk, channel=ch, args=args_json,
                                  idempotency_key=idempotency_key, undo_seconds=None, task_id=task_id)
        if not created:
            if row["action"] != d.name or _canon(row["args"]) != _canon(args_json):
                raise Conflict("Idempotency-Key was already used for a different request",
                               code="idempotency_conflict")
            label = (row.get("result") or {}).get("_label")
            return {**base, "action_id": str(row["id"]), "result": _public(row.get("result")),
                    "undo": _undo_card(row, label), "replayed": True}

        ctx.action_id = row["id"]
        res = d.handler(ctx, parsed)
        undo_payload = res.undo_payload if (d.inverse is not None and res.undo_payload is not None) else None
        stored = {**res.result, "_label": res.label} if res.label else dict(res.result)
        row = log.complete(row["id"], stored, undo_payload=undo_payload, undo_seconds=self.undo_seconds)
        return {**base, "action_id": str(row["id"]), "result": res.result, "undo": _undo_card(row, res.label),
                "replayed": False}

    def undo(self, conn, *, user_id: UUID, action_id: UUID | None, channel: str = "ui") -> dict:
        """Claims the undo atomically (once), then applies the inverse in the same transaction."""
        log = ActionLogRepo(conn)
        if action_id is None:
            last = log.last_undoable(user_id)
            if last is None:
                raise Conflict("Nothing to undo", code="undo_unavailable")
            action_id = last["id"]
        row = log.claim_undo(action_id, user_id)
        if row is None:
            existing = log.get(action_id, user_id)
            if existing is None:
                raise NotFound("action not found")
            reason = ("already undone" if existing["undone_at"] else
                      "not undoable" if not existing["undo_payload"] else "undo window expired")
            raise Conflict(f"Cannot undo: {reason}", code="undo_unavailable", details={"reason": reason})
        d = self.get(row["action"])
        if d.inverse is None:
            raise Conflict("action has no inverse", code="undo_unavailable")
        ctx = ActionContext(conn=conn, user_id=user_id, channel=ActionChannel(channel).value, services=self.services)
        out = d.inverse(ctx, row["undo_payload"], row) or {}
        return {"undone_action_id": str(row["id"]), "action": row["action"], **out}


def _public(result: dict | None) -> dict | None:
    if result is None:
        return None
    return {k: v for k, v in result.items() if k != "_label"}
