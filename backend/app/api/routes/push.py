from __future__ import annotations

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel

from app.api.deps import UserId, repos_dep
from app.core.config import get_settings
from app.core.errors import AppError
from app.providers.push import send_push

router = APIRouter(prefix="/push", tags=["push"])


class Keys(BaseModel):
    p256dh: str
    auth: str


class SubIn(BaseModel):
    endpoint: str
    keys: Keys


@router.get("/public-key")
async def public_key():
    return {"key": get_settings().vapid_public_key or None}


@router.post("/subscribe")
async def subscribe(body: SubIn, user_agent: str | None = Header(default=None), user_id: str = UserId,
                    repos=Depends(repos_dep)):
    if not body.endpoint.startswith("https://"):
        raise AppError("Invalid push endpoint")
    await repos.users.add_push_sub(user_id, body.endpoint, body.keys.p256dh, body.keys.auth, (user_agent or "")[:200])
    return {"ok": True}


class UnsubIn(BaseModel):
    endpoint: str


@router.post("/unsubscribe")
async def unsubscribe(body: UnsubIn, user_id: str = UserId, repos=Depends(repos_dep)):
    await repos.users.delete_push_sub(body.endpoint, user_id)
    return {"ok": True}


@router.post("/test")
async def test_push(user_id: str = UserId, repos=Depends(repos_dep)):
    subs = await repos.users.list_push_subs(user_id)
    if not subs:
        raise AppError("No push subscription on this account yet.", code="no_subscription", status=404)
    results = [await send_push(s, {"title": "BiteMe.ai is set 🎉", "body": "You'll get meal follow-ups here.",
                                   "url": "/today", "tag": "test"}) for s in subs]
    return {"sent": sum(r.ok for r in results), "errors": [r.error for r in results if r.error]}
