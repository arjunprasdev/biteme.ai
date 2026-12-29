"""Meal context captured on every log (B8, v3.1 §7.1): daypart, day_type, season (regional map),
place_region_key, is_travel, channel, company?, occasion?.

* daypart from the user's local eaten_at hour: early_morning 04–07, morning 07–11, midday 11–15,
  afternoon 15–18, evening 18–22, late_night 22–04.
* day_type: 'festival' only for dates listed in data/festivals_v1.json (empty by default — unverified dates are
  not guessed), else weekend (Sat/Sun) / weekday.
* season: data/season_map_v1.json, most specific region prefix of the place where the meal was eaten; a month
  without a mapping → NULL.
* place_region_key: the user's current location (user_locations); is_travel when its state or country differs
  from the home region (profile). Unknown home state → only a country change counts.
* channel: explicit (UI chip / voice) → restaurant log or a restaurant reco session → 'eat_out' → home → 'cooked'
  (a default the user can correct); company/occasion only when given.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import UUID

from app.services.personal import location, places

DATA = Path(__file__).resolve().parents[3] / "data"
CONTEXT_FIELDS = ("channel", "company", "occasion")


@lru_cache(maxsize=1)
def _seasons() -> dict:
    return json.loads((DATA / "season_map_v1.json").read_text())


@lru_cache(maxsize=1)
def _festivals() -> dict:
    return json.loads((DATA / "festivals_v1.json").read_text()).get("dates", {})


def daypart(hour: int) -> str:
    if 4 <= hour < 7:
        return "early_morning"
    if 7 <= hour < 11:
        return "morning"
    if 11 <= hour < 15:
        return "midday"
    if 15 <= hour < 18:
        return "afternoon"
    if 18 <= hour < 22:
        return "evening"
    return "late_night"


def season(region_key: str | None, d: date) -> str | None:
    r = places.parse(region_key)
    if r is None:
        return None
    for lvl in r.levels():                                 # most specific map that has this month
        m = _seasons().get(lvl)
        if m and str(d.month) in m:
            return m[str(d.month)]
    return None


def day_type(region_key: str | None, d: date) -> str:
    r = places.parse(region_key)
    for lvl in (r.levels() if r else []):
        if d.isoformat() in (_festivals().get(lvl) or []):
            return "festival"
    return "weekend" if d.weekday() >= 5 else "weekday"


def is_travel(place: places.Region | None, home: places.Region | None) -> bool:
    if not place or not home:
        return False
    if place.country != home.country:
        return True
    return bool(place.state and home.state and place.state != home.state)


def capture(conn, user_id: UUID, *, eaten_local: datetime, local_date: date, location_kind: str = "home",
            reco_session_id=None, given: dict[str, Any] | None = None) -> dict[str, Any]:
    given = {k: v for k, v in (given or {}).items() if k in CONTEXT_FIELDS and v}
    loc = location.current(conn, user_id)
    rk = loc["region_key"]
    ch = given.get("channel")
    if not ch:
        if location_kind == "restaurant":
            ch = "eat_out"
        elif reco_session_id and (conn.execute("select kind from public.reco_sessions where id = %s",
                                               (reco_session_id,)).fetchone() or {}).get("kind") == "restaurant":
            ch = "eat_out"
        elif location_kind == "home":
            ch = "cooked"
    return {"daypart": daypart(eaten_local.hour), "day_type": day_type(rk, local_date), "season": season(rk, local_date),
            "place_region_key": rk, "is_travel": is_travel(places.parse(rk), location.home_region(conn, user_id)),
            "channel": ch, "company": given.get("company"), "occasion": given.get("occasion")}


def current_keys(conn, user_id: UUID, now_local: datetime, *, channel: str | None = None) -> list[str]:
    """Context keys of 'right now' for the ranker (same vocabulary as preference_stats.context_key)."""
    rk = location.current(conn, user_id)["region_key"]
    keys = [f"daypart={daypart(now_local.hour)}", f"day_type={day_type(rk, now_local.date())}"]
    s = season(rk, now_local.date())
    if s:
        keys.append(f"season={s}")
    if channel:
        keys.append(f"channel={channel}")
    if is_travel(places.parse(rk), location.home_region(conn, user_id)):
        keys.append("is_travel=true")
    return keys
