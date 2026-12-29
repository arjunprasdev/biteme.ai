"""POST /internal/dispatch — trusted cron (x-cron-secret). MERGE: v1 already serves this URL for reminders;
replace the v1 handler body with `run_dispatch_cycle` (do not mount both routers)."""
from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, Header, HTTPException

from app.api.v3.deps import runtime
from app.services.outbox.dispatcher import run_dispatch_cycle

router = APIRouter(tags=["internal"])


@router.post("/internal/dispatch")
def dispatch(x_cron_secret: str | None = Header(default=None), rt=Depends(runtime)):
    secret = rt.settings.cron_secret
    if not secret or not x_cron_secret or not hmac.compare_digest(secret, x_cron_secret):
        raise HTTPException(403, "forbidden")
    return run_dispatch_cycle(rt.factory, rt.senders, services=rt.services)
