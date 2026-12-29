"""Nightly research (B6): top-N dishes per active region still answered with a labelled estimate.

Runs as our own `nightly_resolve` system task (started once per UTC day by the outbox dispatcher), NOT as a
Managed Agents schedule: the agent's function tools execute in our worker, so a hosted schedule would pause on
its first function call with nobody attached to answer it (HANDOFF-B6, deviation).
"""
from __future__ import annotations

import datetime as dt
import os
from collections import defaultdict

from app.services.nutrition.text import norm
from app.services.research.upgrade import research_task_for


def top_n() -> int:
    return int(os.environ.get("BITEME_RESEARCH_NIGHTLY_TOP_N", "20"))


def active_regions(conn, days: int = 30) -> list[str | None]:
    rows = conn.execute("""select distinct region_key from public.user_locations
                            where updated_at > now() - make_interval(days => %s)""", (days,)).fetchall()
    return [r["region_key"] for r in rows] + [None]


def enqueue(conn, n: int | None = None) -> dict:
    """Rank provisional estimates by demand (resolution rows + watchers), per region; start research tasks."""
    n = n or top_n()
    rows = conn.execute(
        """select r.id, r.query, (select count(*) from public.resolution_watchers w where w.resolution_id = r.id) as watchers
             from public.nutrition_resolutions r
            where r.status = 'provisional' and r.provenance = 'estimate'
              and r.created_at > now() - interval '30 days'""").fetchall()
    regions = set(active_regions(conn))
    demand: dict[str | None, dict[str, dict]] = defaultdict(dict)
    for r in rows:
        q = r["query"] or {}
        reg = q.get("region_key")
        reg = reg if reg in regions else None
        d = demand[reg].setdefault(norm(q.get("dish")), {"dish": q.get("dish"), "portion": q.get("portion"),
                                                       "score": 0})
        d["score"] += 1 + int(r["watchers"])
    started, skipped = [], 0
    for reg, dishes in demand.items():
        for d in sorted(dishes.values(), key=lambda x: -x["score"])[:n]:
            t = research_task_for(conn, d["dish"], portion=d["portion"], place=None, region_key=reg)
            if t is None:
                skipped += 1
            else:
                started.append({"dish": d["dish"], "region_key": reg, "task_id": str(t["id"])})
    return {"started": started, "skipped_cooldown": skipped, "date": dt.datetime.now(dt.timezone.utc).date().isoformat()}


def maybe_start(conn, services: dict, now: dt.datetime | None = None) -> dict | None:
    """Called by run_dispatch_cycle: one nightly_resolve task per UTC day after BITEME_RESEARCH_NIGHTLY_HOUR."""
    from app.tasks.runner import TaskRunner
    if services.get("research_agent") is None or os.environ.get("BITEME_RESEARCH_NIGHTLY", "1") in ("0", "false", "off"):
        return None
    now = now or dt.datetime.now(dt.timezone.utc)
    if now.hour < int(os.environ.get("BITEME_RESEARCH_NIGHTLY_HOUR", "21")):      # 21 UTC = 02:30 IST
        return None
    return TaskRunner.start(conn, kind="nightly_resolve", user_id=None, input={"date": now.date().isoformat()},
                            idempotency_key=f"nightly:{now.date().isoformat()}")
