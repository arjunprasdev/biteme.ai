"""Provisional → final, in place (B6).

request_upgrade()  called (via the resolver's on_provisional hook) when a user is shown a labelled estimate.
                   Starts — or joins — ONE global research task per dish (system task: user_id NULL, so the
                   research job and its task row hold no user identifiers), links the resolution to it
                   (nutrition_resolutions.upgrade_task_id) and registers the user's open task as a watcher.
                   Runs inside the caller's transaction: the task, the link and the watcher commit with the
                   card the user sees, or not at all.
publish()          after a record is accepted: re-runs the ladder for every provisional resolution of that dish
                   under its ORIGINAL key (same resolution_id), and appends `value.upgraded` to the research task
                   and to every watching task. menu_items that hold the value are updated too.
"""
from __future__ import annotations

import os
from typing import Any

from psycopg.types.json import Jsonb

from app.db.repos.tasks import TaskRepo
from app.domain.contracts import EventType
from app.domain.vocab import TaskKind
from app.services.nutrition.resolver import NutritionResolver
from app.services.nutrition.text import norm

TERMINAL = ("succeeded", "partially_succeeded", "failed", "cancelled")


def retry_hours() -> float:
    return float(os.environ.get("BITEME_RESEARCH_RETRY_HOURS", "24"))


def handle(task_id) -> dict:
    return {"task_id": str(task_id), "events_url": f"/api/tasks/{task_id}/events", "status": "researching"}


def research_task_for(conn, dish: str, *, portion: str | None, place: str | None, region_key: str | None) -> dict | None:
    """The live research task for this dish, a new one, or None (a recent attempt found nothing — cool-down)."""
    from app.tasks.runner import TaskRunner          # local: tasks import services
    n = norm(dish)
    if not n:
        return None
    latest = conn.execute(
        """select id, status, finished_at, result, (finished_at > now() - %s * interval '1 hour') as recent
             from public.ai_tasks where kind = 'resolve_dish' and user_id is null and input ->> 'dish_norm' = %s
            order by created_at desc limit 1""", (retry_hours(), n)).fetchone()
    if latest and latest["status"] not in TERMINAL:
        return latest
    if latest and latest["recent"] and (latest["result"] or {}).get("outcome") != "accepted":
        return None
    key = f"research:{n}:{latest['id'] if latest else 0}"
    return TaskRunner.start(conn, kind=TaskKind.resolve_dish, user_id=None, idempotency_key=key,
                            input={"dish": dish.strip()[:120], "dish_norm": n, "portion": portion, "place": place,
                                   "region_key": region_key})


def request_upgrade(conn, res, query: dict, *, services: dict, watcher_task_id=None, watcher_user_id=None) -> dict | None:
    if services.get("research_agent") is None or res.resolution_id is None:
        return None
    t = research_task_for(conn, query["dish"], portion=query.get("portion"), place=query.get("place"),
                          region_key=query.get("region_key"))
    if t is None:
        return None
    conn.execute("""update public.nutrition_resolutions set upgrade_task_id = %s
                     where id = %s and status = 'provisional'""", (t["id"], res.resolution_id))
    if watcher_task_id is not None and watcher_task_id != t["id"]:
        conn.execute("""insert into public.resolution_watchers (resolution_id, task_id, user_id) values (%s, %s, %s)
                        on conflict do nothing""", (res.resolution_id, watcher_task_id, watcher_user_id))
    return handle(t["id"])


def provisional_for(conn, task_id, dish_norm: str) -> list[dict]:
    rows = conn.execute(
        """select * from public.nutrition_resolutions
            where status = 'provisional' and (upgrade_task_id = %s or lower(query ->> 'dish') = lower(%s))
            order by id""", (task_id, dish_norm)).fetchall()
    return [r for r in rows if r["upgrade_task_id"] == task_id or norm((r["query"] or {}).get("dish")) == dish_norm]


def publish(conn, task_id, dish_norm: str, *, emit, rules: dict | None = None) -> dict:
    """emit(type, data): the research task's own checkpointed event writer (StepContext.emit)."""
    r = NutritionResolver(conn, rules=rules)              # no hook: publishing never requests another upgrade
    repo = TaskRepo(conn)
    upgraded, notified = [], 0
    for row in provisional_for(conn, task_id, dish_norm):
        q = row["query"] or {}
        res = r.compute(q.get("dish") or "", q.get("portion"), q.get("place"), q.get("region_key"))
        if res.rung == "estimate" or res.nutrition.status != "final":
            continue
        r.persist(row["key_hash"], q, res, upgrade_task_id=task_id)
        data = {"resolution_id": row["id"], "nutrition": res.nutrition.model_dump(mode="json")}
        emit(EventType.value_upgraded, data)
        upgraded.append({"resolution_id": row["id"], "provenance": str(res.nutrition.provenance),
                         "dish": q.get("dish"), "portion": q.get("portion")})
        conn.execute("""update public.menu_items set nutrition = %s, provenance = %s, food_id = coalesce(%s, food_id)
                         where resolution_id = %s""",
                     (Jsonb(res.nutrition.model_dump(mode="json")), str(res.nutrition.provenance), res.food_id, row["id"]))
        for w in conn.execute("""select task_id from public.resolution_watchers
                                  where resolution_id = %s and notified_at is null order by task_id""",
                              (row["id"],)).fetchall():
            repo.append_event(w["task_id"], EventType.value_upgraded.value, data)
            notified += 1
        conn.execute("update public.resolution_watchers set notified_at = now() where resolution_id = %s and notified_at is null",
                     (row["id"],))
    return {"upgraded": upgraded, "watchers_notified": notified}


def bind_hook(services: dict, conn, *, task_id=None, user_id=None):
    """on_provisional for NutritionResolver, bound to the caller's open task (the watcher)."""
    if services.get("research_agent") is None:
        return None

    def hook(res, query: dict) -> Any:
        return request_upgrade(conn, res, query, services=services, watcher_task_id=task_id, watcher_user_id=user_id)
    return hook
