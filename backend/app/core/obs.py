"""Structured logging + trace context (B9).

Every log line written while a task step, an assistant tool or an HTTP request is running carries its ids:

    {"ts": "...", "level": "INFO", "logger": "biteme.tasks", "msg": "step.finished",
     "request_id": "…", "task_id": "…", "task_kind": "recommend", "step_no": 2, "step": "rank",
     "step_id": "<task_id>/2", "tool": "recommend_meals", "data": {"ms": 41.2}}

* Context lives in a ContextVar, so it follows the code into `asyncio` tasks and into threads started with
  `contextvars.copy_context().run` (the runner, the tool pool and `resilience.call_with_timeout` do this).
* `scope(**fields)` adds fields for a block; nested scopes inherit outer fields.
* `configure_logging()` installs the JSON formatter on the root logger (BITEME_LOG_FORMAT=json|text,
  BITEME_LOG_LEVEL). MERGE: call it from v1's main.py instead of `logging.basicConfig`.
* No user identifiers are added to log context (task_id is the join key); `data` must not carry PII.
"""
from __future__ import annotations

import contextvars
import json
import logging
import os
import sys
import uuid
from datetime import datetime, timezone
from typing import Any

_CTX: contextvars.ContextVar[dict[str, Any]] = contextvars.ContextVar("biteme_obs", default={})
FIELDS = ("request_id", "task_id", "task_kind", "step_no", "step", "step_id", "tool", "provider", "voice_session")


def current() -> dict[str, Any]:
    return dict(_CTX.get())


class scope:                                                       # noqa: N801 — used like a function
    """Context manager adding trace fields for a block. Class-based on purpose: a generator-based manager that is
    never exited (e.g. a BaseException escaping a step) would reset the variable later, at garbage collection,
    in whatever context is current then."""

    def __init__(self, **fields: Any):
        self.fields = fields
        self._tok: contextvars.Token | None = None

    def __enter__(self) -> dict[str, Any]:
        new = {**_CTX.get(), **{k: v for k, v in self.fields.items() if v is not None}}
        if "task_id" in new and "step_no" in new and "step_id" not in self.fields:
            new["step_id"] = f"{new['task_id']}/{new['step_no']}"
        self._tok = _CTX.set(new)
        return new

    def __exit__(self, *exc: Any) -> None:
        if self._tok is not None:
            _CTX.reset(self._tok)
            self._tok = None


def bind(**fields: Any) -> contextvars.Token:
    """Non-block form (for long-lived async sessions). Pair with `unbind(token)`."""
    return _CTX.set({**_CTX.get(), **{k: v for k, v in fields.items() if v is not None}})


def unbind(token: contextvars.Token) -> None:
    _CTX.reset(token)


def event(logger: logging.Logger, msg: str, level: int = logging.INFO, **data: Any) -> None:
    """Log a named event with structured `data` (rendered as the `data` object by JsonFormatter)."""
    if logger.isEnabledFor(level):
        logger.log(level, msg, extra={"data": data})


class ContextFilter(logging.Filter):
    """Copies the trace context onto each record (so any formatter can use %(task_id)s etc.)."""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = _CTX.get()
        for k in FIELDS:
            if not hasattr(record, k):
                setattr(record, k, ctx.get(k))
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        ctx = _CTX.get()
        out: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        for k in FIELDS:
            v = getattr(record, k, None)
            if v is None:
                v = ctx.get(k)
            if v is not None:
                out[k] = v
        data = getattr(record, "data", None)
        if data:
            out["data"] = data
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str, ensure_ascii=False)


TEXT_FORMAT = "%(asctime)s %(levelname)s %(name)s [task=%(task_id)s step=%(step_no)s tool=%(tool)s] %(message)s"


def configure_logging(fmt: str | None = None, level: str | None = None, stream=None) -> logging.Handler:
    """Idempotent: replaces a handler previously installed by this function."""
    fmt = (fmt or os.environ.get("BITEME_LOG_FORMAT", "json")).lower()
    level = (level or os.environ.get("BITEME_LOG_LEVEL", "INFO")).upper()
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_biteme", False):
            root.removeHandler(h)
    h = logging.StreamHandler(stream or sys.stdout)
    h._biteme = True                                   # type: ignore[attr-defined]
    h.addFilter(ContextFilter())
    h.setFormatter(JsonFormatter() if fmt == "json" else logging.Formatter(TEXT_FORMAT))
    root.addHandler(h)
    root.setLevel(level)
    return h


# ---------------------------------------------------------------- HTTP request ids (pure ASGI: safe for SSE/WS)
class RequestContextMiddleware:
    """Binds `request_id` (incoming `X-Request-Id` if sane, else a new one) for the whole request and echoes it
    on the response. Pure ASGI so streaming responses (SSE) and WebSockets are not buffered."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope_, receive, send):
        if scope_["type"] not in ("http", "websocket"):
            return await self.app(scope_, receive, send)
        rid = None
        for k, v in scope_.get("headers") or []:
            if k == b"x-request-id":
                s = v.decode("latin-1")[:64]
                rid = s if s.replace("-", "").isalnum() else None
        rid = rid or uuid.uuid4().hex
        tok = bind(request_id=rid)

        async def send_wrapper(msg):
            if msg["type"] == "http.response.start":
                msg = {**msg, "headers": list(msg.get("headers") or []) + [(b"x-request-id", rid.encode())]}
            await send(msg)
        try:
            await self.app(scope_, receive, send_wrapper)
        finally:
            unbind(tok)
