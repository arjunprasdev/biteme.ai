"""FastAPI dependencies for v3 routes.

MERGE (required): override `current_user_id` with v1's Supabase JWT dependency, e.g.
    app.dependency_overrides[current_user_id] = v1_auth.current_user_id
or edit this function to call it. The fallback below only accepts `X-Debug-User-Id` when BITEME_ENV=test.
"""
from __future__ import annotations

from uuid import UUID

from fastapi import Header, HTTPException, Request

from app.core.settings_v3 import get_settings


def current_user_id(x_debug_user_id: str | None = Header(default=None)) -> UUID:
    if get_settings().env == "test" and x_debug_user_id:
        try:
            return UUID(x_debug_user_id)
        except ValueError:
            pass
    raise HTTPException(status_code=401, detail="not authenticated")


def runtime(request: Request):
    """The V3Runtime attached to app.state by `install_v3` (factory, runner, executor, senders)."""
    rt = getattr(request.app.state, "v3", None)
    if rt is None:
        raise HTTPException(status_code=503, detail="v3 runtime not installed")
    return rt
