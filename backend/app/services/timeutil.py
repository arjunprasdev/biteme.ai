from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

SLOTS = ("breakfast", "lunch", "snack", "dinner")
SLOT_SHARE = {"breakfast": 0.25, "lunch": 0.35, "snack": 0.10, "dinner": 0.30}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def tz(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "Asia/Kolkata")
    except Exception:  # noqa: BLE001
        return ZoneInfo("Asia/Kolkata")


def local_date(dt: datetime, tzname: str | None) -> date:
    return dt.astimezone(tz(tzname)).date()


def slot_for(dt: datetime, tzname: str | None) -> str:
    t = dt.astimezone(tz(tzname)).time()
    if t < time(10, 30):
        return "breakfast"
    if t < time(15, 30):
        return "lunch"
    if t < time(18, 30):
        return "snack"
    return "dinner"


def remaining_slots(slot: str) -> list[str]:
    return list(SLOTS[SLOTS.index(slot):])


def shift_out_of_quiet(due: datetime, tzname: str | None, quiet_start: str, quiet_end: str) -> datetime:
    """If `due` falls inside the user's quiet hours, move it to the end of quiet hours (local)."""
    z = tz(tzname)
    local = due.astimezone(z)
    qs = time.fromisoformat(quiet_start)
    qe = time.fromisoformat(quiet_end)
    t = local.time()
    in_quiet = (qs <= t or t < qe) if qs > qe else (qs <= t < qe)
    if not in_quiet:
        return due
    end_day = local.date() if t < qe else local.date() + timedelta(days=1)
    return datetime.combine(end_day, qe, tzinfo=z).astimezone(timezone.utc)
