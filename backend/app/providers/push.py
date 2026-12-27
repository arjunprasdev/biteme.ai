"""Web Push (VAPID). Delivers to the phone's notification banner via the service worker."""
import json

from pywebpush import WebPushException, webpush

from app.core.config import get_settings


class Gone(Exception):
    """Subscription expired/unsubscribed (HTTP 404/410) -> delete it."""


def send(sub: dict, title: str, body: str, url: str = "/", tag: str | None = None) -> None:
    s = get_settings()
    payload = json.dumps({"title": title, "body": body, "url": url, "tag": tag or "biteme"})
    try:
        webpush(subscription_info={"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}},
                data=payload, vapid_private_key=s.vapid_private_key,
                vapid_claims={"sub": s.vapid_subject}, ttl=3600)
    except WebPushException as e:
        code = getattr(e.response, "status_code", None)
        if code in (404, 410):
            raise Gone() from e
        raise
