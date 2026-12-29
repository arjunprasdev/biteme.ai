"""Location service (B8): GPS (consented, rounded) → IP geolocation → profile, written to user_locations.

Consent (profiles.location_consent): 'gps' → GPS then IP; 'ip_only' → IP; 'none' or NULL (never asked) →
profile only. Raw coordinates never reach the DB (ContextRepo rounds to 2 dp) and a GPS fix is only used
when it falls within BITEME_GPS_MATCH_KM of a known city (places_v1.json) — no guessing.

IP provider: BITEME_IPGEO_PROVIDER = none (default) | ipinfo (needs BITEME_IPGEO_TOKEN). The ipinfo JSON
fields used (city, region, country) are from its public docs and were NOT called live in B8.
"""
from __future__ import annotations

import ipaddress
import os
import time
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from app.db.repos.context import ContextRepo
from app.providers.resilience import guarded
from app.services.personal import places


@dataclass
class IpPlace:
    country: str
    state: str | None = None
    city: str | None = None


class IpGeo(Protocol):
    def lookup(self, ip: str) -> IpPlace | None: ...


class IpinfoGeo:
    def __init__(self, token: str, client=None, ttl_s: int = 3600):
        import httpx
        self.token, self.ttl = token, ttl_s
        self.http = client or httpx.Client(timeout=3.0)
        self._cache: dict[str, tuple[float, IpPlace | None]] = {}

    def lookup(self, ip: str) -> IpPlace | None:
        hit = self._cache.get(ip)
        if hit and time.monotonic() - hit[0] < self.ttl:
            return hit[1]

        def call():
            r = self.http.get(f"https://ipinfo.io/{ip}/json", params={"token": self.token})
            r.raise_for_status()
            return r.json()
        j = guarded("ip_geo", call)
        cc = (j.get("country") or "").upper() or None
        out = None
        if cc:
            city = places.find_city(j.get("city"))
            out = IpPlace(cc, places.state_code(cc, j.get("region")) or (city or {}).get("state"),
                          city["city"] if city and city["country"] == cc else None)
        self._cache[ip] = (time.monotonic(), out)
        return out


def default_ip_geo() -> IpGeo | None:
    if (os.environ.get("BITEME_IPGEO_PROVIDER") or "none").lower() == "ipinfo" and os.environ.get("BITEME_IPGEO_TOKEN"):
        return IpinfoGeo(os.environ["BITEME_IPGEO_TOKEN"])
    return None


def public_ip(ip: str | None) -> str | None:
    try:
        return ip if ip and ipaddress.ip_address(ip).is_global else None
    except ValueError:
        return None


def _gps_fresh_hours() -> float:
    return float(os.environ.get("BITEME_GPS_FRESH_HOURS", "12"))


def profile_region(conn, user_id: UUID) -> places.Region:
    p = conn.execute("select region_state, home_city, home_country from public.profiles where user_id = %s",
                     (user_id,)).fetchone() or {}
    country = (p.get("home_country") or "IN").upper()
    city = places.find_city(p.get("home_city"))
    if city and city["country"] == country:
        return places.Region(country, city["state"], city["city"])
    return places.Region(country, places.state_code(country, p.get("region_state")))


def refresh(conn, user_id: UUID, *, gps: tuple[float, float] | None = None, ip: str | None = None,
            ip_geo: IpGeo | None = None) -> dict[str, Any]:
    """Apply the precedence and store the winner. Returns {region_key, label, source, consent, notes[]}."""
    repo = ContextRepo(conn)
    consent = (conn.execute("select location_consent from public.profiles where user_id = %s", (user_id,))
               .fetchone() or {}).get("location_consent")
    notes: list[str] = []
    cur = repo.get_location(user_id)
    if gps is not None:
        if consent != "gps":
            notes.append("gps_ignored_no_consent")
        else:
            c = places.nearest_city(*gps)
            if c:
                row = repo.upsert_location(user_id, source="gps", country=c["country"], state=c["state"],
                                           city=c["city"], lat=gps[0], lon=gps[1])
                return _out(row, consent, notes)
            notes.append("gps_unmatched")
    if (cur and cur["source"] == "gps" and consent == "gps"
            and conn.execute("select now() - %s < make_interval(hours => %s) as fresh",
                             (cur["updated_at"], _gps_fresh_hours())).fetchone()["fresh"]):
        return _out(cur, consent, notes)                          # a fresh GPS fix beats IP
    ip = public_ip(ip)
    if ip and consent in ("gps", "ip_only"):
        geo = ip_geo if ip_geo is not None else default_ip_geo()
        if geo is not None:
            try:
                p = geo.lookup(ip)
            except Exception:                                     # noqa: BLE001 — IP lookup is best effort
                p, _ = None, notes.append("ip_lookup_failed")
            if p:
                row = repo.upsert_location(user_id, source="ip", country=p.country, state=p.state, city=p.city)
                return _out(row, consent, notes)
        else:
            notes.append("ip_provider_not_configured")
    r = profile_region(conn, user_id)
    row = repo.upsert_location(user_id, source="profile", country=r.country, state=r.state, city=r.city)
    return _out(row, consent, notes)


def _out(row: dict, consent, notes) -> dict[str, Any]:
    return {"region_key": row["region_key"], "label": places.label(row["region_key"]), "source": row["source"],
            "city": row.get("city"), "state": row.get("state"), "country": row.get("country"),
            "consent": consent, "notes": notes}


def current(conn, user_id: UUID) -> dict[str, Any]:
    """Stored location, else profile (not written). Never calls a provider (hot path)."""
    row = ContextRepo(conn).get_location(user_id)
    if row:
        return _out(row, None, [])
    r = profile_region(conn, user_id)
    return {"region_key": r.key, "label": places.label(r.key), "source": "profile", "city": r.city,
            "state": r.state, "country": r.country, "consent": None, "notes": []}


def home_region(conn, user_id: UUID) -> places.Region:
    return profile_region(conn, user_id)
