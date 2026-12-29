"""Region-aware priors and source chips (B8).

Prior (0..1) of a candidate dish / meal template for the user's region:
  1.0  the dish or template is tagged with the user's state (foods.region_states / meal_templates.region_states)
  0.5  same country: the dish's dataset (indb → IN, usda → US) or its cuisine (indian → IN, global → US)
  0.0  otherwise.
It is one weighted ranking feature (never a filter), so a Bengaluru and a US-CA user see different candidates
for the same request without anything being hidden.

Source chip: "<short source> · Based on <place> sources", where <place> is the most specific level shared by
the source's region (dataset country or nutrient_sources.region_key) and the user's region. No shared level →
no place phrase (USDA values shown in Bengaluru are not "Bengaluru sources").
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from app.domain.contracts import Nutrition
from app.services.personal import places

CLASSIFICATION = Path(__file__).resolve().parents[3] / "data" / "rules" / "classification_v1.json"
SHORT = {"indb": "INDB", "ifct": "IFCT", "usda_foundation": "USDA", "usda_sr_legacy": "USDA", "usda_fndds": "USDA",
         "usda_branded": "USDA", "indb_us_fct": "INDB", "indb_uk_fct": "INDB", "indb_usda_nrf": "INDB"}


@lru_cache(maxsize=1)
def family_cuisine() -> dict[str, str]:
    rules = json.loads(CLASSIFICATION.read_text())["rules"]
    out: dict[str, str] = {}
    for r in rules:
        if r.get("cuisine") and r["family"] not in out:
            out[r["family"]] = r["cuisine"]
    return out


def _state_hit(tags, region: places.Region | None) -> bool:
    if not region or not region.state or not tags:
        return False
    return region.state in tags or f"{region.country}-{region.state}" in tags


def dish_fit(region: places.Region | None, *, region_states=(), source: str | None = None,
             family: str | None = None) -> float:
    if region is None:
        return 0.0
    if region.country == "IN" and _state_hit(region_states, region):
        return 1.0
    if region.country != "IN" and _state_hit(region_states, region):      # 'US-CA' style tags
        return 1.0
    country = ({"indb": "IN", "usda": "US"}.get(source or "")
               or places.cuisine_country(family_cuisine().get(family or "")))
    return 0.5 if country == region.country else 0.0


def template_fit(region: places.Region | None, tpl: dict) -> float:
    if region is None:
        return 0.0
    if _state_hit(tpl.get("region_states") or [], region):
        return 1.0
    return 0.5 if places.cuisine_country(tpl.get("cuisine")) == region.country else 0.0


def preferred_datasets(region_key: str | None) -> list[str]:
    """Food-source order for the resolver's dish rung (equal-score ties)."""
    r = places.parse(region_key)
    return ["usda", "indb"] if r and r.country == "US" else ["indb", "usda"]


# ---------------------------------------------------------------- source chip
def _source_rows(conn, n: Nutrition) -> dict[int, dict]:
    ids = [s.source_id for s in n.sources if s.source_id]
    if not ids or conn is None:
        return {}
    rows = conn.execute("select id, code, kind, region_key, publisher from public.nutrient_sources where id = any(%s)",
                        (ids,)).fetchall()
    return {r["id"]: r for r in rows}


def shared_place(source_region: str | None, user_region: str | None) -> str | None:
    s, u = places.parse(source_region), places.parse(user_region)
    if not s or not u:
        return None
    for lvl in u.levels():                                   # most specific first
        if (s.key + "-").startswith(lvl + "-") or s.key == lvl:
            return places.label(lvl)
    return None


def source_chip(conn, n: Nutrition, region_key: str | None) -> dict:
    prov = n.provenance if isinstance(n.provenance, str) else n.provenance.value
    rows = _source_rows(conn, n)
    best_place, best_depth, shorts = None, -1, []
    for s in n.sources:
        row = rows.get(s.source_id or -1) or {}
        code = row.get("code")
        sh = SHORT.get(code or "") or row.get("publisher") or s.publisher or s.title
        if sh and sh not in shorts:
            shorts.append(sh)                                 # a mixed combo names every source family
        src_region = row.get("region_key") or places.source_country(code)
        place = shared_place(src_region, region_key)
        if place:
            depth = len(places.parse(src_region).levels())
            if depth > best_depth:
                best_place, best_depth = place, depth
    base = " + ".join(shorts[:2]) + (" + more" if len(shorts) > 2 else "") if shorts else prov
    label = f"{base} · Based on {best_place} sources" if best_place else base
    return {"card": "source_chip", "provenance": prov, "label": label, "place": best_place,
            "sources": [s.model_dump(mode="json") for s in n.sources]}
