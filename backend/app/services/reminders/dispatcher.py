"""Delivers due reminders. State lives in Postgres, so it survives restarts and is safe to run from
several API instances (claim uses FOR UPDATE SKIP LOCKED) or from an external cron hitting /internal/dispatch."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from app.db.repos import Repos
from app.providers.push import send_push
from app.services.timeutil import utcnow

log = logging.getLogger("dispatcher")


def push_payload(rem: dict) -> dict:
    p = rem.get("payload") or {}
    return {"title": p.get("title", "BiteMe.ai"), "body": p.get("body", ""), "url": f"/today?log={rem['id']}",
            "tag": f"followup-{rem['id']}", "reminder_id": rem["id"]}


async def dispatch_due(repos: Repos, now: datetime | None = None, sender=send_push) -> dict:
    now = now or utcnow()
    stats = {"expired": 0, "claimed": 0, "push": 0, "in_app": 0, "failed": 0}
    expired = await repos.reminders.expire(now)
    stats["expired"] = len(expired)
    for e in expired:
        await repos.users.add_event(e["user_id"], "followup_ignored", {"reminder_id": e["id"]})
    await repos.reminders.release_stuck(now - timedelta(minutes=10))
    claimed = await repos.reminders.claim_due(now)
    stats["claimed"] = len(claimed)
    for rem in claimed:
        subs = await repos.users.list_push_subs(rem["user_id"])
        if not subs:
            await repos.reminders.mark_sent(rem["id"], "in_app")
            stats["in_app"] += 1
        else:
            delivered, errors = 0, []
            payload = push_payload(rem)
            for sub in subs:
                res = await sender(sub, payload)
                if res.ok:
                    delivered += 1
                    await repos.users.mark_push(sub["endpoint"], True)
                elif res.gone:
                    await repos.users.delete_push_sub(sub["endpoint"])
                else:
                    errors.append(res.error or "unknown")
                    await repos.users.mark_push(sub["endpoint"], False)
            if delivered:
                await repos.reminders.mark_sent(rem["id"], "push", "; ".join(errors) or None)
                stats["push"] += 1
            elif errors:
                await repos.reminders.mark_failed(rem["id"], "; ".join(errors)[:500])
                stats["failed"] += 1
            else:  # every subscription was gone -> still visible in-app
                await repos.reminders.mark_sent(rem["id"], "in_app")
                stats["in_app"] += 1
        await repos.users.add_event(rem["user_id"], "followup_sent", {"reminder_id": rem["id"]})
    if stats["claimed"] or stats["expired"]:
        log.info("dispatch", extra={"data": stats})
    return stats
