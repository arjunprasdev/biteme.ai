"""Recommendation context: goal, targets, today's intake, slot budget, diet/allergen constraints, region.

MERGE: v1 `services/habit/context.py::build_context` is the authority (slot shares, budget cap, 150 kcal
floor, profile meal times). This mirrors its documented rules (ARCHITECTURE 2 §services) so B4 runs
standalone; swap in the v1 function when merging and keep the field names below.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID

from app.services import intake_v3 as intake
from app.services.personal import location, memory
from app.services.personal.places import label as place_label

SLOT_SHARE = {"breakfast": 0.25, "lunch": 0.35, "snack": 0.10, "dinner": 0.30}
BUDGET_CAP = 1.2          # a slot may use up to 120 % of its planned share
BUDGET_FLOOR = 150.0      # kcal (v1 rule)
DEFAULT_KCAL_TARGET = 2000.0   # only when the user has no active goal; flagged in the result


@dataclass
class RecoContext:
    user_id: UUID
    slot: str
    local_date: date
    diet_pref: str = "veg"
    allergies: list[str] = field(default_factory=list)
    avoided: list[str] = field(default_factory=list)
    goal_type: str | None = None
    targets: dict[str, float] = field(default_factory=dict)
    eaten: dict[str, float] = field(default_factory=dict)
    remaining_kcal: float = 0.0
    budget_kcal: float = BUDGET_FLOOR
    region_key: str | None = None
    state_code: str | None = None
    country: str = "IN"
    assumed_target: bool = False
    likes: list[dict] = field(default_factory=list)          # B8: stated likes (memory) → context_fit evidence
    memory_version: str = ""                                 # B8: part of the home-picks context hash

    @property
    def region(self):
        from app.services.personal.places import parse
        return parse(self.region_key)

    def snapshot(self) -> dict[str, Any]:
        return {"slot": self.slot, "local_date": self.local_date.isoformat(), "goal_type": self.goal_type,
                "targets": self.targets, "eaten": self.eaten, "remaining_kcal": round(self.remaining_kcal),
                "budget_kcal": round(self.budget_kcal), "region_key": self.region_key,
                "diet_pref": self.diet_pref, "assumed_target": self.assumed_target,
                "place": place_label(self.region_key)}

    def chip(self) -> str:
        return f"~{round(self.budget_kcal)} kcal for {self.slot}"


def _state_from_region(rk: str | None) -> tuple[str | None, str]:
    if not rk:
        return None, "IN"
    parts = rk.split("-")
    return (parts[1] if len(parts) > 1 else None), parts[0]


def build_context(conn, user_id: UUID, slot: str | None = None, local_date: date | None = None) -> RecoContext:
    p = conn.execute(
        """select diet_pref, allergies, avoided_foods, region_state, home_country from public.profiles
            where user_id = %s""", (user_id,)).fetchone() or {}
    now = intake.user_now(conn, user_id)
    d = local_date or now.date()
    s = slot or intake.default_slot(now)
    g = conn.execute("select type, targets from public.goals where user_id = %s and active", (user_id,)).fetchone()
    targets = {k: float(v) for k, v in ((g or {}).get("targets") or {}).items() if isinstance(v, (int, float))}
    assumed = "kcal" not in targets
    target_kcal = targets.get("kcal", DEFAULT_KCAL_TARGET)
    eaten = intake.day_summary(conn, user_id, d)["totals"]
    remaining = max(0.0, target_kcal - eaten.get("kcal", 0.0))
    planned = target_kcal * SLOT_SHARE.get(s, 0.3)
    budget = max(BUDGET_FLOOR, min(remaining, planned * BUDGET_CAP))
    rk = location.current(conn, user_id)["region_key"]        # B8: GPS → IP → profile (stored by the location service)
    st, country = _state_from_region(rk)
    mem = memory.effects(conn, user_id)                       # B8: stated facts are hard filters / evidence
    return RecoContext(user_id=user_id, slot=s, local_date=d, diet_pref=mem.diet or p.get("diet_pref") or "veg",
                       allergies=sorted(set(list(p.get("allergies") or []) + mem.allergies)),
                       avoided=sorted(set(list(p.get("avoided_foods") or []) + mem.avoided)),
                       goal_type=(g or {}).get("type"), targets=targets, eaten=eaten, remaining_kcal=remaining,
                       budget_kcal=budget, region_key=rk, state_code=st, country=country, assumed_target=assumed,
                       likes=mem.likes, memory_version=mem.version)
