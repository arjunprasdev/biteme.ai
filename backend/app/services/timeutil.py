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


def slot_for(dt: datetime, tzname: str | None, meal_times: dict | None = None) -> str:
    t = dt.astimezone(tz(tzname)).time()
    if meal_times:
        routine = {"breakfast": "08:00", "lunch": "13:00", "snack": "17:00", "dinner": "20:00", **meal_times}
        def distance(slot):
            moment = time.fromisoformat(routine[slot])
            difference = abs(moment.hour * 60 + moment.minute - t.hour * 60 - t.minute)
            return min(difference, 1440 - difference)
        return min(SLOTS, key=distance)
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
