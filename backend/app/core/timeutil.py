from datetime import datetime
from zoneinfo import ZoneInfo

SLOTS = ("breakfast", "lunch", "snack", "dinner")
DEFAULT_SLOT_SHARE = {"breakfast": 0.25, "lunch": 0.35, "snack": 0.10, "dinner": 0.30}


def now_local(tz: str) -> datetime:
    try:
        return datetime.now(ZoneInfo(tz))
    except Exception:  # noqa: BLE001
        return datetime.now(ZoneInfo("Asia/Kolkata"))


def meal_slot_for(dt: datetime) -> str:
    h = dt.hour + dt.minute / 60
    if 4 <= h < 11:
        return "breakfast"
    if 11 <= h < 16:
        return "lunch"
    if 16 <= h < 19:
        return "snack"
    return "dinner"


def remaining_slots(current: str) -> list[str]:
    return list(SLOTS[SLOTS.index(current):])
