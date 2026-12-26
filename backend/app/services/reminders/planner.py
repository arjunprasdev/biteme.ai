from __future__ import annotations

from datetime import datetime, timedelta

from app.core.config import get_settings
from app.db.repos import Repos
from app.services.timeutil import shift_out_of_quiet, utcnow

COPY = {
    "restaurant": ("What did you end up ordering? 🍽️", "Tap to log it in seconds — it sharpens your next picks."),
    "home": ("What did you cook today? 🍲", "Log it in one tap so today's numbers stay right."),
}


async def schedule_followup(repos: Repos, ctx, *, session_id: str, kind: str, top_names: list[str],
                            now: datetime | None = None) -> dict | None:
    s = get_settings()
    now = now or utcnow()
    # A newer recommendation supersedes an unsent follow-up from the last 45 minutes (user re-scanned / re-asked).
    await repos.reminders.cancel_open_followups(ctx.user_id, created_after=now - timedelta(minutes=45))
    p = ctx.profile
    due = shift_out_of_quiet(now + timedelta(minutes=s.followup_delay_min), p.get("timezone"),
                             p.get("quiet_start") or "22:00", p.get("quiet_end") or "07:30")
    title, body = COPY.get(kind, COPY["home"])
    return await repos.reminders.create(
        ctx.user_id, kind="meal_followup", reco_session_id=session_id, due_at=due,
        expires_at=due + timedelta(hours=s.followup_expires_hours),
        payload={"title": title, "body": body, "reco_kind": kind, "top_names": top_names[:3], "slot": ctx.slot})
