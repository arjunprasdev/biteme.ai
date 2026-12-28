"""Location, context preferences and precomputed Home picks (ARCHITECTURE-v3.1 §7, migration 008).

Coordinates are rounded to 2 decimals (~1 km) here, so raw GPS never reaches the database. Choosing between
GPS, IP and the profile home city (precedence GPS → IP → profile) is the location service's job (B8)."""
from __future__ import annotations

from datetime import date

from app.domain.models import LocationSource, Slot

from .base import J, Conn, Repo, inserted

LOCATION = "user_id::text, city, state, country, region_key, lat_round, lon_round, source, updated_at"
STAT = ("user_id::text, context_key, subject_type, subject, count, smoothed_score, evidence_ids::text[] as evidence_ids, "
        "computed_at")
PICKS = "user_id::text, local_date, slot, context_hash, picks, computed_at, expires_at"


class ContextRepo(Repo):
    # ---------- location ----------
    async def get_location(self, user_id: str) -> dict | None:
        return await self.one(f"select {LOCATION} from user_locations where user_id=%s", (user_id,))

    async def set_location(self, user_id: str, *, region_key: str, source: LocationSource, city: str | None = None,
                           state: str | None = None, country: str | None = None, lat: float | None = None,
                           lon: float | None = None) -> dict:
        lat_r = round(lat, 2) if lat is not None else None
        lon_r = round(lon, 2) if lon is not None else None
        return inserted(await self.one(
            f"insert into user_locations (user_id, city, state, country, region_key, lat_round, lon_round, source) "
            f"values (%s, %s, %s, %s, %s, %s, %s, %s) on conflict (user_id) do update set city=excluded.city, "
            f"state=excluded.state, country=excluded.country, region_key=excluded.region_key, "
            f"lat_round=excluded.lat_round, lon_round=excluded.lon_round, source=excluded.source, updated_at=now() "
            f"returning {LOCATION}", (user_id, city, state, country, region_key, lat_r, lon_r, source)))

    async def clear_location(self, user_id: str) -> bool:
        """Consent withdrawn: forget the stored location."""
        return await self.exec("delete from user_locations where user_id=%s", (user_id,)) > 0

    # ---------- context preferences (rebuilt by the deterministic habit builder) ----------
    async def replace_preference_stats(self, user_id: str, rows: list[dict], *, conn: Conn | None = None) -> int:
        """Swap the user's stats for a fresh computation in one transaction.
        rows: [{context_key, subject_type, subject, count, smoothed_score, evidence_ids?}]"""
        async with self._use(conn, tx=True) as c:
            await self.exec("delete from preference_stats where user_id=%s", (user_id,), conn=c)
            if rows:
                async with c.cursor() as cur:
                    await cur.executemany(
                        "insert into preference_stats (user_id, context_key, subject_type, subject, count, "
                        "smoothed_score, evidence_ids) values (%s, %s, %s, %s, %s, %s, %s::uuid[])",
                        [(user_id, r["context_key"], r["subject_type"], r["subject"], r["count"], r["smoothed_score"],
                          list(r.get("evidence_ids") or [])) for r in rows])
            return len(rows)

    async def preference_stats(self, user_id: str, context_keys: list[str] | None = None) -> list[dict]:
        return await self.all(
            f"select {STAT} from preference_stats where user_id=%(u)s "
            f"and (%(k)s::text[] is null or context_key = any(%(k)s::text[])) order by smoothed_score desc",
            {"u": user_id, "k": context_keys})

    # ---------- precomputed Home picks ----------
    async def get_home_picks(self, user_id: str, local_date: date, slot: Slot) -> dict | None:
        return await self.one(
            f"select {PICKS} from home_picks_cache where user_id=%s and local_date=%s and slot=%s and expires_at > now()",
            (user_id, local_date, slot))

    async def put_home_picks(self, user_id: str, local_date: date, slot: Slot, *, context_hash: str, picks: dict,
                             ttl_minutes: int = 180) -> dict:
        return inserted(await self.one(
            f"insert into home_picks_cache (user_id, local_date, slot, context_hash, picks, expires_at) "
            f"values (%s, %s, %s, %s, %s, now() + make_interval(mins => %s)) on conflict (user_id, local_date, slot) "
            f"do update set context_hash=excluded.context_hash, picks=excluded.picks, computed_at=now(), "
            f"expires_at=excluded.expires_at returning {PICKS}",
            (user_id, local_date, slot, context_hash, J(picks), ttl_minutes)))

    async def invalidate_home_picks(self, user_id: str, local_date: date | None = None, *,
                                    conn: Conn | None = None) -> int:
        """After a log, goal change or location change the cached picks are stale."""
        return await self.exec(
            "delete from home_picks_cache where user_id=%(u)s and (%(d)s::date is null or local_date=%(d)s)",
            {"u": user_id, "d": local_date}, conn=conn)
