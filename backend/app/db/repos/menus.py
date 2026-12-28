from __future__ import annotations

from .base import J, Repo, inserted


class MenuRepo(Repo):
    async def create_scan(self, user_id: str, *, image_paths: list[str], raw_text: str | None, slot: str | None,
                          restaurant_name: str | None) -> str:
        row = await self.one("insert into menu_scans (user_id, image_paths, raw_text, slot, restaurant_name) "
                             "values (%s,%s,%s,%s,%s) returning id::text",
                             (user_id, image_paths, raw_text, slot, restaurant_name))
        return row["id"]  # type: ignore[index]

    async def update_scan(self, scan_id: str, **fields) -> None:
        if not fields:
            return
        sets = ", ".join(f"{k}=%s" for k in fields)
        if fields.get("status") in ("done", "failed"):
            sets += ", completed_at=now()"
        await self.exec(f"update menu_scans set {sets} where id=%s", (*fields.values(), scan_id))

    async def get_scan(self, user_id: str, scan_id: str) -> dict | None:
        return await self.one("select id::text, status, error, session_id::text, restaurant_name, created_at "
                              "from menu_scans where id=%s and user_id=%s", (scan_id, user_id))

    async def add_items(self, user_id: str, scan_id: str, items: list[dict]) -> list[str]:
        ids: list[str] = []
        async with self.pool.connection() as c:
            async with c.transaction():
                for it in items:
                    cur = await c.execute(
                        "insert into menu_items (scan_id, user_id, name, section, price, description, declared, "
                        "food_id, match_score, nutrition, provenance) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                        "returning id::text",
                        (scan_id, user_id, it["name"], it.get("section"), it.get("price"), it.get("description"),
                         J(it.get("declared")) if it.get("declared") else None, it.get("food_id"),
                         it.get("match_score"), J(it.get("nutrition")) if it.get("nutrition") else None,
                         it.get("provenance")))
                    ids.append(inserted(await cur.fetchone())["id"])
        return ids
