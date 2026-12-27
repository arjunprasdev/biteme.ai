from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.core.auth import CurrentUser, current_user
from app.core.config import get_settings
from app.db.repos import users
from app.providers import push

router = APIRouter(prefix="/push", tags=["push"])


class Keys(BaseModel):
    p256dh: str
    auth: str


class Subscription(BaseModel):
    endpoint: str
    keys: Keys


@router.get("/public-key")
def public_key():
    return {"public_key": get_settings().vapid_public_key}


@router.post("/subscribe", status_code=201)
def subscribe(sub: Subscription, request: Request, u: CurrentUser = Depends(current_user)):
    users.save_push_subscription(u.id, sub.endpoint, sub.keys.p256dh, sub.keys.auth, request.headers.get("user-agent"))
    users.add_consent(u.id, "push", True)
    return {"ok": True}


@router.post("/test")
def test(u: CurrentUser = Depends(current_user)):
    """Sends a real notification to every device this user subscribed (lands in the phone's banner)."""
    sent = 0
    for s in users.push_subscriptions(u.id):
        try:
            push.send(s, "BiteMe.ai is ready 🍽️", "Notifications work. I'll nudge you after meals to log what you ate.",
                      url="/", tag="biteme-test")
            sent += 1
        except push.Gone:
            users.delete_push_subscription(s["endpoint"])
    return {"sent": sent}
