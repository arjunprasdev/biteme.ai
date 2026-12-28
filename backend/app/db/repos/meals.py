from __future__ import annotations

from datetime import date, datetime

from app.core.errors import AppError

from .base import J, Repo, inserted


class MealsRepo(Repo):
    async def create(self, user_id: str, *, eaten_at: datetime, local_date: date, slot: str, location: str,
                     source: str, reco_session_id: str | None, reminder_id: str | None, note: str | None,
                     items: list[dict]) -> str:
        async with self.pool.connection() as c:
            async with c.transaction():
                if reminder_id:
                    # Lock the follow-up until both the log and answer are durable.
                    row = await (await c.execute("select status from reminders where user_id=%s and id=%s for update",
                                                 (user_id, reminder_id))).fetchone()
                    if not row or row["status"] not in ("scheduled", "sending", "sent"):
                        raise AppError("This follow-up is no longer open.", status=409)
                    await c.execute("update reminders set status='answered', answered_at=now() where id=%s", (reminder_id,))
                cur = await c.execute(
                    "insert into meal_logs (user_id, eaten_at, local_date, slot, location, source, reco_session_id, "
                    "reminder_id, note) values (%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id::text",
                    (user_id, eaten_at, local_date, slot, location, source, reco_session_id, reminder_id, note))
                mid = inserted(await cur.fetchone())["id"]
                for it in items:
                    await c.execute(
                        "insert into meal_log_items (meal_log_id, user_id, name, food_id, reco_item_id, servings, "
                        "quantity_g, nutrition, tags, provenance, confidence) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (mid, user_id, it["name"], it.get("food_id"), it.get("reco_item_id"), it.get("servings", 1),
                         it.get("quantity_g"), J(it["nutrition"]), it.get("tags", []), it["provenance"],
                         it.get("confidence", 0.7)))
                return mid

    async def list_range(self, user_id: str, from_date: date, to_date: date) -> list[dict]:
        """Meals with nested items, newest first."""
        return await self.all(
            "select m.id::text, m.eaten_at, m.local_date, m.slot, m.location, m.source, m.reco_session_id::text, m.note, "
            "  coalesce(json_agg(json_build_object('id', i.id, 'name', i.name, 'food_id', i.food_id, "
            "    'servings', i.servings, 'quantity_g', i.quantity_g, 'nutrition', i.nutrition, 'tags', i.tags, "
            "    'provenance', i.provenance, 'confidence', i.confidence, 'reco_item_id', i.reco_item_id)) "
            "    filter (where i.id is not null), '[]') as items "
            "from meal_logs m left join meal_log_items i on i.meal_log_id = m.id "
            "where m.user_id=%s and m.deleted_at is null and m.local_date between %s and %s "
            "group by m.id order by m.eaten_at desc", (user_id, from_date, to_date))

    async def soft_delete(self, user_id: str, meal_id: str) -> bool:
        return await self.exec("update meal_logs set deleted_at=now() where id=%s and user_id=%s and deleted_at is null",
                               (meal_id, user_id)) > 0
