from __future__ import annotations

from datetime import datetime

from .base import J, Repo, inserted

PROFILE_COLS = ("display_name", "sex", "birth_year", "height_cm", "weight_kg", "activity_level", "diet_pref",
                "allergies", "avoided_foods", "cuisines", "meal_times", "history_consent", "conditions", "region_state", "preferred_language", "timezone", "quiet_start", "quiet_end")


class UsersRepo(Repo):
    async def get_profile(self, user_id: str) -> dict | None:
        row = await self.one("select *, onboarded_at is not null as onboarded from profiles where user_id=%s", (user_id,))
        if row:
            for k in ("quiet_start", "quiet_end"):
                row[k] = row[k].strftime("%H:%M") if row.get(k) else None
            for k in ("height_cm", "weight_kg"):
                row[k] = float(row[k]) if row.get(k) is not None else None
        return row

    async def upsert_profile(self, user_id: str, data: dict, *, mark_onboarded: bool) -> dict:
        cols = [c for c in PROFILE_COLS if c in data]
        vals = [J(data[c]) if c == 'meal_times' else data[c] for c in cols]
        insert_cols = ", ".join(["user_id", *cols, "onboarded_at"])
        placeholders = ", ".join(["%s"] * (len(cols) + 1) + ["case when %s then now() end"])
        updates = ", ".join([f"{c}=excluded.{c}" for c in cols] +
                            ["updated_at=now()",
                             "onboarded_at=coalesce(profiles.onboarded_at, excluded.onboarded_at)"])
        await self.exec(f"insert into profiles ({insert_cols}) values ({placeholders}) "
                        f"on conflict (user_id) do update set {updates}", (user_id, *vals, mark_onboarded))
        return await self.get_profile(user_id)  # type: ignore[return-value]

    async def get_active_goal(self, user_id: str) -> dict | None:
        return await self.one("select id::text, type, targets, started_at from goals where user_id=%s and active", (user_id,))

    async def set_goal(self, user_id: str, goal_type: str, targets: dict) -> dict:
        async with self.pool.connection() as c:
            async with c.transaction():
                await c.execute("update goals set active=false, ended_at=now() where user_id=%s and active", (user_id,))
                cur = await c.execute("insert into goals (user_id, type, targets) values (%s,%s,%s) "
                                      "returning id::text, type, targets, started_at", (user_id, goal_type, J(targets)))
                return inserted(await cur.fetchone())

    # ---- push ----
    async def list_push_subs(self, user_id: str) -> list[dict]:
        return await self.all("select id::text, endpoint, p256dh, auth from push_subscriptions where user_id=%s", (user_id,))

    async def add_push_sub(self, user_id: str, endpoint: str, p256dh: str, auth: str, ua: str | None) -> None:
        await self.exec("insert into push_subscriptions (user_id, endpoint, p256dh, auth, user_agent) values (%s,%s,%s,%s,%s) "
                        "on conflict (endpoint) do update set user_id=excluded.user_id, p256dh=excluded.p256dh, "
                        "auth=excluded.auth, failed_count=0", (user_id, endpoint, p256dh, auth, ua))

    async def delete_push_sub(self, endpoint: str, user_id: str | None = None) -> None:
        if user_id is not None:
            await self.exec("delete from push_subscriptions where endpoint=%s and user_id=%s", (endpoint, user_id))
        else:
            await self.exec("delete from push_subscriptions where endpoint=%s", (endpoint,))

    async def mark_push(self, endpoint: str, ok: bool) -> None:
        if ok:
            await self.exec("update push_subscriptions set last_success_at=now(), failed_count=0 where endpoint=%s", (endpoint,))
        else:
            await self.exec("update push_subscriptions set failed_count=failed_count+1 where endpoint=%s", (endpoint,))

    # ---- habit events ----
    async def add_event(self, user_id: str, type_: str, payload: dict | None = None) -> None:
        await self.exec("insert into habit_events (user_id, type, payload) values (%s,%s,%s)", (user_id, type_, J(payload or {})))

    async def list_events(self, user_id: str, since: datetime) -> list[dict]:
        return await self.all("select type, payload, created_at from habit_events where user_id=%s and created_at>=%s",
                              (user_id, since))
