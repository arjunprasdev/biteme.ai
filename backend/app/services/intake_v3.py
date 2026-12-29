"""Meal writes shared by actions (confirm_log, answer_followup, delete_meal, undo) — B3.

MERGE: v1 has `app/db/repos/meals.py` (locks + answers a reminder in the same transaction as the meal
insert) and a habit rebuild service. These functions mirror that behaviour with plain SQL so the B3
overlay runs standalone; when merging, delegate to the v1 repo where semantics match and keep the
B3-only parts (action_id, provenance validation, undo payloads, outbox rebuild).

Storage convention: one meal_log_items row per item with `servings = 1` and `nutrition` = totals for the
logged portion (`quantity_g`). Day totals are a plain sum — correct whether or not a reader multiplies
by `servings`.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from app.services.personal import meal_context
from app.db.repos.context import ContextRepo
from app.db.repos.outbox import OutboxRepo
from app.domain.contracts import Nutrition

NUTRIENT_KEYS = ("kcal", "protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g", "sodium_mg", "sfa_g")
LOG_SOURCE_BY_CHANNEL = {"ui": "manual", "voice": "voice", "assistant": "assistant", "system": "manual"}
STANDALONE_LOG_CANCEL_HOURS = 4          # architecture §reminders: a current-day log cancels unchosen follow-ups


def user_tz(conn, user_id: UUID) -> ZoneInfo:
    r = conn.execute("select timezone from public.profiles where user_id = %s", (user_id,)).fetchone()
    try:
        return ZoneInfo((r or {}).get("timezone") or "Asia/Kolkata")
    except Exception:                    # invalid tz string in profile
        return ZoneInfo("Asia/Kolkata")


def user_now(conn, user_id: UUID) -> datetime:
    return datetime.now(user_tz(conn, user_id))


def default_slot(local: datetime) -> str:
    """Fallback slot by clock. MERGE: v1 build_context uses profile meal_times — prefer it."""
    h = local.hour + local.minute / 60
    if h < 11:
        return "breakfast"
    if h < 16:
        return "lunch"
    if h < 19:
        return "snack"
    return "dinner"


def _eaten_at(conn, user_id: UUID, local_date: date) -> datetime:
    tz = user_tz(conn, user_id)
    now = datetime.now(tz)
    if local_date == now.date():
        return now
    return datetime.combine(local_date, time(13, 0), tz)       # past/future day: midday, user tz


def create_meal(conn, user_id: UUID, *, slot: str, local_date: date, items: list[dict[str, Any]], source: str,
                location: str = "home", reminder_id: UUID | None = None, reco_session_id: UUID | None = None,
                action_id: UUID | None = None, note: str | None = None, context: dict | None = None) -> dict:
    """items: [{name, nutrition: Nutrition-dict, quantity_g?, food_id?, reco_item_id?}].
    Every item's nutrition is validated against the Nutrition contract (provenance + sources)."""
    if not items:
        raise ValueError("a meal needs at least one item")
    checked = [Nutrition.model_validate(i["nutrition"]) for i in items]
    eaten = _eaten_at(conn, user_id, local_date)
    mc = meal_context.capture(conn, user_id, eaten_local=eaten, local_date=local_date, location_kind=location,
                              reco_session_id=reco_session_id, given=context)          # B8: on every log
    meal = conn.execute(
        """insert into public.meal_logs (user_id, eaten_at, local_date, slot, location, source, reco_session_id,
                                         reminder_id, note, action_id, daypart, day_type, season, place_region_key,
                                         is_travel, channel, company, occasion)
           values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning *""",
        (user_id, eaten, local_date, slot, location, source, reco_session_id, reminder_id, note, action_id,
         mc["daypart"], mc["day_type"], mc["season"], mc["place_region_key"], mc["is_travel"], mc["channel"],
         mc["company"], mc["occasion"])).fetchone()
    rows = []
    for it, n in zip(items, checked):
        rows.append(conn.execute(
            """insert into public.meal_log_items (meal_log_id, user_id, name, food_id, reco_item_id, servings,
                                                  quantity_g, nutrition, provenance, confidence)
               values (%s, %s, %s, %s, %s, 1, %s, %s, %s, %s) returning *""",
            (meal["id"], user_id, it["name"], it.get("food_id"), it.get("reco_item_id"),
             it.get("quantity_g"), Jsonb(n.model_dump(mode="json")), n.provenance.value if hasattr(n.provenance, "value")
             else n.provenance, round(float(n.confidence), 2))).fetchone())
    meal["items"] = rows
    return meal


def cancel_unchosen_followups(conn, user_id: UUID, local_date: date) -> list[str]:
    """A standalone CURRENT-DAY log cancels scheduled follow-ups from the last 4 h that have no chosen
    dish. Returns ids (stored in the undo payload so undo can restore them)."""
    if local_date != user_now(conn, user_id).date():
        return []
    rows = conn.execute(
        """update public.reminders set status = 'cancelled'
            where user_id = %s and kind = 'meal_followup' and status = 'scheduled'
              and created_at > now() - make_interval(hours => %s)
              and (payload -> 'chosen') is null
        returning id""", (user_id, STANDALONE_LOG_CANCEL_HOURS)).fetchall()
    return [str(r["id"]) for r in rows]


def restore_reminders(conn, user_id: UUID, ids: list[str], status: str = "scheduled") -> int:
    if not ids:
        return 0
    return conn.execute(
        "update public.reminders set status = %s where user_id = %s and id = any(%s::uuid[]) and status = 'cancelled'",
        (status, user_id, ids)).rowcount


def soft_delete_meal(conn, user_id: UUID, meal_id: UUID) -> dict | None:
    return conn.execute(
        """update public.meal_logs set deleted_at = now() where id = %s and user_id = %s and deleted_at is null
        returning *""", (meal_id, user_id)).fetchone()


def restore_meal(conn, user_id: UUID, meal_id: UUID) -> dict | None:
    return conn.execute(
        """update public.meal_logs set deleted_at = null where id = %s and user_id = %s and deleted_at is not null
        returning *""", (meal_id, user_id)).fetchone()


def on_intake_changed(conn, user_id: UUID, local_date: date) -> None:
    """Habit Garden only changes from confirmed intake: rebuild via the outbox (deduped per user and
    minute so a burst of edits triggers one rebuild) and drop cached home picks for that day."""
    from app.services.personal import home_picks           # B8: invalidate + precompute the current slot
    home_picks.after_change(conn, user_id, "log")
    bucket = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    OutboxRepo(conn).enqueue("analytics", {"event": "habits_rebuild", "user_id": str(user_id),
                                           "local_date": local_date.isoformat()},
                             user_id=user_id, dedupe_key=f"habits_rebuild:{user_id}:{bucket}", delay_seconds=2)


def day_summary(conn, user_id: UUID, local_date: date) -> dict:
    """DaySummaryCard payload (CONTRACTS §4.2). Targets = current active goal (history is not snapshotted)."""
    meals = conn.execute(
        """select m.id, m.slot, m.eaten_at, m.source,
                  coalesce(json_agg(json_build_object('id', i.id, 'name', i.name, 'quantity_g', i.quantity_g,
                                    'nutrition', i.nutrition) order by i.name)
                           filter (where i.id is not null), '[]') as items
             from public.meal_logs m left join public.meal_log_items i on i.meal_log_id = m.id
            where m.user_id = %s and m.local_date = %s and m.deleted_at is null
            group by m.id order by m.eaten_at""", (user_id, local_date)).fetchall()
    totals = {k: 0.0 for k in NUTRIENT_KEYS}
    for m in meals:
        for it in m["items"]:
            for k in NUTRIENT_KEYS:
                v = (it["nutrition"] or {}).get(k)
                if v is not None:
                    totals[k] += float(v)
    g = conn.execute("select targets from public.goals where user_id = %s and active", (user_id,)).fetchone()
    targets = {k: float(v) for k, v in ((g or {}).get("targets") or {}).items() if isinstance(v, (int, float))}
    remaining = {k: round(targets[k] - totals.get(k, 0.0), 1) for k in targets if k in totals}
    return {"card": "day_summary", "local_date": local_date.isoformat(),
            "totals": {k: round(v, 1) for k, v in totals.items()}, "targets": targets, "remaining": remaining,
            "meals": [{"id": str(m["id"]), "slot": m["slot"], "eaten_at": m["eaten_at"].isoformat(),
                       "source": m["source"], "items": m["items"]} for m in meals]}


def parse_local_date(v: str | date | None, conn, user_id: UUID) -> date:
    if v is None:
        return user_now(conn, user_id).date()
    d = v if isinstance(v, date) else date.fromisoformat(v)
    if d > user_now(conn, user_id).date() + timedelta(days=1):
        raise ValueError("local_date is in the future")
    return d
