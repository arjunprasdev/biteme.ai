"""Web Push (VAPID) sender. Delivers to the OS notification banner via the browser push service."""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass

from app.core.config import get_settings

log = logging.getLogger("push")


@dataclass
class PushResult:
    ok: bool
    gone: bool = False  # subscription expired/unsubscribed -> delete it
    error: str | None = None


def _send_sync(sub: dict, payload: dict) -> PushResult:
    s = get_settings()
    if not (s.vapid_private_key and s.vapid_public_key):
        return PushResult(ok=False, error="VAPID keys not configured")
    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        return PushResult(ok=False, error="pywebpush not installed")
    try:
        webpush(
            subscription_info={"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}},
            data=json.dumps(payload),
            vapid_private_key=s.vapid_private_key,
            vapid_claims={"sub": s.vapid_subject},
            ttl=60 * 60 * 6,
            headers={"Urgency": "normal"},
        )
        return PushResult(ok=True)
    except WebPushException as e:  # type: ignore[misc]
        code = getattr(getattr(e, "response", None), "status_code", None)
        return PushResult(ok=False, gone=code in (404, 410), error=f"{code}: {e}")
    except Exception as e:  # noqa: BLE001
        return PushResult(ok=False, error=str(e))


async def send_push(sub: dict, payload: dict) -> PushResult:
    return await asyncio.to_thread(_send_sync, sub, payload)
