"""Precomputed Home picks (B8, v3.1 §4.2): GET /api/home-picks is served from home_picks_cache.

Warm path = one primary-key read, no ranking (→ "0 ms" Home). The cache is kept honest by INVALIDATION:
every change that alters the inputs drops the user's rows (meal logged/undone/deleted, goal/targets, memory
facts, location, habit rebuild). A miss/stale read returns the last picks it has (if any, marked stale) and
schedules a `precompute_picks` task; the task stamps the row with context_hash (goal + intake + location +
rules + memory + preference stats) for tracing and skips work when an identical row already exists.
Triggers: app open (GET), slot change (GET for a new slot; the next slot is precomputed too), after every log.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import date
from typing import Any
from uuid import UUID

from app.domain.vocab import Slot
from app.services.nutrition.rules import load_rules, rules_version

NEXT_SLOT = {"breakfast": "lunch", "lunch": "snack", "snack": "dinner", "dinner": None}


def ttl_minutes() -> int:
    return int(os.environ.get("BITEME_PICKS_TTL_MINUTES", "180"))


def context_hash(conn, user_id: UUID, local_date: date, slot: str) -> str:
    from app.services.reco.context import build_context
    ctx = build_context(conn, user_id, slot, local_date)
    prefs = conn.execute("select max(computed_at) as t from public.preference_stats where user_id = %s",
                         (user_id,)).fetchone()["t"]
    basis = {"slot": slot, "date": local_date.isoformat(), "goal": ctx.goal_type, "targets": ctx.targets,
             "eaten_kcal": round((ctx.eaten.get("kcal") or 0) / 10) * 10, "region": ctx.region_key,
             "diet": ctx.diet_pref, "allergies": ctx.allergies, "avoided": ctx.avoided,
             "memory": ctx.memory_version, "prefs": prefs.isoformat() if prefs else None,
             "rules": rules_version(load_rules(conn))}
    return hashlib.sha256(json.dumps(basis, sort_keys=True, default=str).encode()).hexdigest()[:24]


def read(conn, user_id: UUID, local_date: date, slot: str) -> dict | None:
    """The single warm-path query (PK lookup)."""
    return conn.execute(
        """select picks, context_hash, computed_at, expires_at, expires_at > now() as fresh
             from public.home_picks_cache where user_id = %s and local_date = %s and slot = %s""",
        (user_id, local_date, Slot(slot).value)).fetchone()


def schedule(conn, user_id: UUID, local_date: date, slot: str, reason: str) -> dict:
    from app.tasks.runner import TaskRunner
    h = context_hash(conn, user_id, local_date, slot)
    bucket = int(time.time() // 1800)                        # a stale-by-TTL row with the same hash can recompute
    t = TaskRunner.start(conn, kind="precompute_picks", user_id=user_id,
                         input={"slot": slot, "local_date": local_date.isoformat(), "reason": reason},
                         idempotency_key=f"picks:{local_date}:{slot}:{h}:{bucket}")
    return {"task_id": str(t["id"]), "events_url": f"/api/tasks/{t['id']}/events", "context_hash": h}


def compute(conn, user_id: UUID, local_date: date, slot: str, services: dict | None = None) -> dict[str, Any]:
    from app.db.repos.context import ContextRepo
    from app.services.reco import service
    h = context_hash(conn, user_id, local_date, slot)
    row = read(conn, user_id, local_date, slot)
    if row and row["fresh"] and row["context_hash"] == h:
        return {"skipped": True, "context_hash": h, "items": len(row["picks"]["card"]["items"])}
    out = service.run(conn, user_id, context="home", slot=slot, services=services or {}, persist=True)
    sid = out["card"].get("session_id")
    if sid:   # B9: mark precompute sessions so retention can purge unused ones (never ordinary reco history)
        conn.execute("""update public.reco_sessions set input = input || '{"origin": "home_picks"}'::jsonb
                         where id = %s""", (sid,))
    picks = {"card": out["card"], "context": out["context"]}
    ContextRepo(conn).put_home_picks(user_id, local_date, slot, h, picks, ttl_minutes=ttl_minutes())
    return {"skipped": False, "context_hash": h, "items": len(out["card"]["items"]), "card": out["card"]}


def after_change(conn, user_id: UUID, reason: str) -> dict | None:
    """Invalidate + precompute the current slot (called after logs and habit rebuilds)."""
    from app.db.repos.context import ContextRepo
    from app.services import intake_v3 as intake
    ContextRepo(conn).invalidate_home_picks(user_id)
    now = intake.user_now(conn, user_id)
    try:
        return schedule(conn, user_id, now.date(), intake.default_slot(now), reason)
    except Exception:                                           # noqa: BLE001 — picks are an optimisation
        return None
