from __future__ import annotations

from .base import J, Repo, inserted


class RecoRepo(Repo):
    async def create_session(self, user_id: str, *, kind: str, slot: str | None, input_: dict, context: dict,
                             language: str, scan_id: str | None, items: list[dict]) -> tuple[str, list[str]]:
        async with self.pool.connection() as c:
            async with c.transaction():
                cur = await c.execute(
                    "insert into reco_sessions (user_id, kind, scan_id, slot, input, context_snapshot, language) "
                    "values (%s,%s,%s,%s,%s,%s,%s) returning id::text",
                    (user_id, kind, scan_id, slot, J(input_), J(context), language))
                sid = inserted(await cur.fetchone())["id"]
                ids = []
                for it in items:
                    cur = await c.execute(
                        "insert into reco_items (session_id, user_id, tier, rank, name, food_id, menu_item_id, nutrition, "
                        "provenance, confidence, serving_desc, reasons, tweaks, score) "
                        "values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id::text",
                        (sid, user_id, it["tier"], it["rank"], it["name"], it.get("food_id"), it.get("menu_item_id"),
                         J(it["nutrition"]), it["provenance"], it["confidence"], it.get("serving_desc"),
                         it.get("reasons", []), it.get("tweaks", []), it.get("score")))
                    ids.append(inserted(await cur.fetchone())["id"])
                return sid, ids

    async def save_envelope(self, session_id: str, envelope: dict) -> None:
        await self.exec("update reco_sessions set envelope=%s where id=%s", (J(envelope), session_id))

    async def get_session(self, user_id: str, session_id: str) -> dict | None:
        return await self.one("select id::text, kind, slot, envelope, created_at, language from reco_sessions "
                              "where id=%s and user_id=%s", (session_id, user_id))

    async def get_items(self, user_id: str, session_id: str) -> list[dict]:
        return await self.all("select id::text, tier, rank, name, food_id, nutrition, provenance, confidence, serving_desc "
                              "from reco_items where session_id=%s and user_id=%s order by "
                              "array_position(array['best','better','good'], tier), rank", (session_id, user_id))
