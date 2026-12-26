from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, Header, HTTPException

from app.api.deps import repos_dep
from app.core.config import get_settings
from app.services.reminders.dispatcher import dispatch_due

router = APIRouter(prefix="/internal", tags=["internal"])


@router.post("/dispatch")
async def dispatch(x_cron_secret: str | None = Header(default=None), repos=Depends(repos_dep)):
    secret = get_settings().cron_secret
    if not secret or not x_cron_secret or not hmac.compare_digest(secret, x_cron_secret):
        raise HTTPException(401, "bad cron secret")
    return await dispatch_due(repos)
