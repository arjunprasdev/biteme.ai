from __future__ import annotations

from .base import J, Repo


class HabitsRepo(Repo):
    async def get(self, user_id: str) -> dict | None:
        return await self.one("select stats, insights, feedback, computed_at from habit_profiles where user_id=%s", (user_id,))

    async def upsert(self, user_id: str, stats: dict, insights: list[dict]) -> None:
        await self.exec("insert into habit_profiles (user_id, stats, insights, computed_at) values (%s,%s,%s,now()) "
                        "on conflict (user_id) do update set stats=excluded.stats, insights=excluded.insights, "
                        "computed_at=now(), version=habit_profiles.version+1", (user_id, J(stats), J(insights)))

    async def feedback(self, user_id: str, insight_id: str, accurate: bool) -> bool:
        return await self.exec("update habit_profiles set feedback=feedback || %s "
                               "where user_id=%s and insights @> %s",
                               (J({insight_id: accurate}), user_id, J([{"id": insight_id}]))) > 0
