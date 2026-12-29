"""Context & personalisation (008): location, preference stats, precomputed home picks."""
from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from app.domain.vocab import LocationConsent, LocationSource, PreferenceSubject, Slot


def region_key(country: str | None, state: str | None = None, city: str | None = None) -> str:
    """'IN-KA-Bengaluru' | 'US-CA' | 'IN'. Country/state as ISO-ish codes; resolver falls back city→state→country."""
    parts = [p for p in ((country or "IN").upper(), (state or "").upper() or None, city) if p]
    return "-".join(parts)


class ContextRepo:
    def __init__(self, conn):
        self.c = conn

    # ---- location ----
    def set_consent(self, user_id: UUID, consent: LocationConsent | str) -> dict | None:
        """Returns the previous consent (for undo). 'none' also deletes the stored location."""
        v = LocationConsent(consent).value
        prev = self.c.execute("select location_consent from public.profiles where user_id = %s for update",
                              (user_id,)).fetchone()
        if prev is None:
            raise LookupError(f"no profile for user {user_id}")
        self.c.execute("update public.profiles set location_consent = %s, updated_at = now() where user_id = %s",
                       (v, user_id))
        if v == "none":
            self.c.execute("delete from public.user_locations where user_id = %s", (user_id,))
        return prev

    def upsert_location(self, user_id: UUID, *, source: LocationSource | str, country: str | None,
                        state: str | None = None, city: str | None = None,
                        lat: float | None = None, lon: float | None = None) -> dict:
        """Coordinates are rounded to 2 dp (~1 km) before storage; raw GPS never reaches the DB."""
        return self.c.execute(
            """insert into public.user_locations (user_id, city, state, country, region_key, lat_round, lon_round, source)
               values (%s, %s, %s, %s, %s, round(%s::numeric, 2), round(%s::numeric, 2), %s)
               on conflict (user_id) do update set city = excluded.city, state = excluded.state,
                   country = excluded.country, region_key = excluded.region_key, lat_round = excluded.lat_round,
                   lon_round = excluded.lon_round, source = excluded.source, updated_at = now()
               returning *""",
            (user_id, city, state, country, region_key(country, state, city), lat, lon,
             LocationSource(source).value)).fetchone()

    def get_location(self, user_id: UUID) -> dict | None:
        return self.c.execute("select * from public.user_locations where user_id = %s", (user_id,)).fetchone()

    # ---- preference stats (rebuilt by the habit builder) ----
    def replace_preferences(self, user_id: UUID, rows: list[dict[str, Any]]) -> int:
        """Full rebuild for one user: delete + insert in the caller's transaction.
        rows: [{context_key, subject_type, subject, count, smoothed_score, evidence_ids}]"""
        self.c.execute("delete from public.preference_stats where user_id = %s", (user_id,))
        if not rows:
            return 0
        with self.c.cursor() as cur:
            cur.executemany(
                """insert into public.preference_stats
                     (user_id, context_key, subject_type, subject, count, smoothed_score, evidence_ids)
                   values (%s, %s, %s, %s, %s, %s, %s)""",
                [(user_id, r["context_key"], PreferenceSubject(r["subject_type"]).value, r["subject"], r["count"],
                  r["smoothed_score"], r.get("evidence_ids", [])) for r in rows])
        return len(rows)

    def top_preferences(self, user_id: UUID, context_keys: list[str], subject_type: PreferenceSubject | str = "family",
                        min_count: int = 3, limit: int = 5) -> list[dict]:
        """Only patterns with at least `min_count` evidence meals are used (no guessing from 1-2 meals)."""
        return self.c.execute(
            """select * from public.preference_stats
                where user_id = %s and context_key = any(%s) and subject_type = %s and count >= %s
                order by smoothed_score desc limit %s""",
            (user_id, context_keys, PreferenceSubject(subject_type).value, min_count, limit)).fetchall()

    # ---- home picks cache ----
    def get_home_picks(self, user_id: UUID, local_date: date, slot: Slot | str, context_hash: str) -> dict | None:
        """Hit only if fresh AND computed for the same context (goal, intake, location, rules)."""
        return self.c.execute(
            """select * from public.home_picks_cache
                where user_id = %s and local_date = %s and slot = %s and context_hash = %s and expires_at > now()""",
            (user_id, local_date, Slot(slot).value, context_hash)).fetchone()

    def put_home_picks(self, user_id: UUID, local_date: date, slot: Slot | str, context_hash: str,
                       picks: dict | list, ttl_minutes: int = 180) -> dict:
        return self.c.execute(
            """insert into public.home_picks_cache (user_id, local_date, slot, context_hash, picks, expires_at)
               values (%s, %s, %s, %s, %s, now() + make_interval(mins => %s))
               on conflict (user_id, local_date, slot) do update set context_hash = excluded.context_hash,
                   picks = excluded.picks, computed_at = now(), expires_at = excluded.expires_at
               returning *""",
            (user_id, local_date, Slot(slot).value, context_hash, Jsonb(picks), ttl_minutes)).fetchone()

    def invalidate_home_picks(self, user_id: UUID, local_date: date | None = None) -> int:
        """Called after a meal is logged/undone or the goal changes. B8: rows are EXPIRED, not deleted, so Home can
        still show the last picks (marked stale) while `precompute_picks` refreshes them."""
        cur = self.c.execute(
            """update public.home_picks_cache set expires_at = least(expires_at, now())
                where user_id = %s and (%s::date is null or local_date = %s) and expires_at > now()""",
            (user_id, local_date, local_date))
        return cur.rowcount
