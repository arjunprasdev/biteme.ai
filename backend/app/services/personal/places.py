"""Region keys, gazetteer and place labels (B8). Pure functions over data/places_v1.json."""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.services.nutrition.text import norm

DATA = Path(__file__).resolve().parents[3] / "data" / "places_v1.json"


@lru_cache(maxsize=1)
def data() -> dict:
    return json.loads(DATA.read_text())


@dataclass(frozen=True)
class Region:
    country: str
    state: str | None = None
    city: str | None = None

    @property
    def key(self) -> str:
        return "-".join(p for p in (self.country, self.state, self.city) if p)

    def levels(self) -> list[str]:
        """Most specific first: ['IN-KA-Bengaluru', 'IN-KA', 'IN']."""
        out = [self.country]
        if self.state:
            out.insert(0, f"{self.country}-{self.state}")
            if self.city:
                out.insert(0, f"{self.country}-{self.state}-{self.city}")
        return out


def parse(region_key: str | None) -> Region | None:
    if not region_key:
        return None
    parts = region_key.split("-", 2)
    return Region(parts[0].upper(), parts[1].upper() if len(parts) > 1 and parts[1] else None,
                  parts[2] if len(parts) > 2 and parts[2] else None)


def label(region_key: str | None) -> str | None:
    """Most specific human name: city → state name → country name."""
    r = parse(region_key)
    if r is None:
        return None
    if r.city:
        return r.city
    if r.state:
        return data()["states"].get(r.country, {}).get(r.state, r.state)
    return data()["countries"].get(r.country, r.country)


def state_code(country: str | None, name: str | None) -> str | None:
    """'Karnataka' | 'KA' → 'KA' (IN/US tables only)."""
    if not name:
        return None
    states = data()["states"].get((country or "").upper(), {})
    up = name.strip().upper()
    if up in states:
        return up
    n = norm(name)
    return next((code for code, full in states.items() if norm(full) == n), None)


def find_city(name: str | None) -> dict | None:
    n = norm(name)
    if not n:
        return None
    for c in data()["cities"]:
        if norm(c["city"]) == n or n in c["aliases"]:
            return c
    return None


def _km(lat1, lon1, lat2, lon2) -> float:
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 12742 * math.asin(math.sqrt(a))


def nearest_city(lat: float, lon: float, max_km: float | None = None) -> dict | None:
    max_km = float(max_km if max_km is not None else os.environ.get("BITEME_GPS_MATCH_KM", "50"))
    best = min(data()["cities"], key=lambda c: _km(lat, lon, c["lat"], c["lon"]))
    return best if _km(lat, lon, best["lat"], best["lon"]) <= max_km else None


def source_country(code: str | None) -> str | None:
    return data()["dataset_country"].get(code or "")


def cuisine_country(cuisine: str | None) -> str | None:
    return data()["cuisine_country"].get(cuisine or "")
