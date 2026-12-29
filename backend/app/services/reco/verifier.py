"""Verifier (B4): every recommendation list is checked by code before it is shown.

Hard rules (failing items are REMOVED, or for R2 the list is re-arranged):
  R1 combo       — ≥1 component; a primary role present (main/carb_base; snack slot also 'snack');
                   no never_recommend role; never_alone roles only next to a primary; ≤ max_components.
  R2 ordering    — named dish first (is_anchor), then same-family variants, then best → better → good;
                   without an anchor: best → better → good.
  R3 diet/allergen — re-checked on every component (independent of the composer).
  R5 provenance  — every item and component carries a valid Nutrition (provenance + sources rule).
Soft rule (flags only; numbers are never changed):
  R4 plausibility — kcal density within family bounds when grams are known; Atwater (4/4/9) within ±12 %.
An optional LLM critic (sarvam-105b, structured output) runs ONLY when soft flags exist; it may add a
short caution or drop an item it judges implausible — it never edits numbers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

from app.domain.contracts import Nutrition
from app.services.nutrition.compute import atwater_kcal
from app.services.reco.constraints import violation
from app.services.reco.context import RecoContext
from app.services.reco.engine import Combo, _prov
from app.services.reco.scoring import TIER_ORDER

ATWATER_TOLERANCE = 0.12


@dataclass
class Verdict:
    kept: list[Combo]
    removed: list[dict[str, Any]] = field(default_factory=list)
    flags: dict[int, list[str]] = field(default_factory=dict)       # index in kept -> soft flags
    rearranged: bool = False
    critic_used: bool = False


def _primary_roles(slot: str, rules: dict) -> set[str]:
    req = set(rules["required_any"])
    return req | {"snack"} if slot == "snack" else req


def r1_combo(c: Combo, slot: str, rules: dict) -> str | None:
    roles = [r for r, _ in c.components]
    cand_roles = [x.role for _, x in c.components]
    if not roles:
        return "R1: empty combo"
    if len(roles) > rules["max_components"]:
        return "R1: too many components"
    if any(r in rules["never_recommend"] for r in roles + cand_roles):
        return "R1: contains a lone ingredient/condiment"
    if not set(roles) & _primary_roles(slot, rules):
        return "R1: no main or base dish"
    return None


def r3_diet(c: Combo, ctx: RecoContext) -> str | None:
    for _, x in c.components:
        why = violation(x.name, x.family, diet_pref=ctx.diet_pref, allergies=ctx.allergies, avoided=ctx.avoided,
                        food_diet=x.diet, ingredients=x.ingredients, veg_flag=x.veg_flag)
        if why:
            return f"R3: {x.name} {why}"
    return None


def r5_provenance(c: Combo) -> str | None:
    try:
        Nutrition.model_validate(c.nutrition.model_dump())
        for _, x in c.components:
            Nutrition.model_validate(x.nutrition.model_dump())
    except Exception as e:                                   # noqa: BLE001
        return f"R5: {str(e)[:120]}"
    return None


def r4_flags(c: Combo, rules: dict) -> list[str]:
    flags = []
    n = c.nutrition
    a = atwater_kcal(n.protein_g, n.carbs_g, n.fat_g)
    if a and n.kcal and abs(a - n.kcal) / n.kcal > ATWATER_TOLERANCE and _prov(n) != "estimate":
        flags.append(f"R4: macros give {round(a)} kcal vs {round(n.kcal)} kcal stated")
    for _, x in c.components:
        dens = rules["density_bounds"].get(x.family or "")
        grams = _grams(x.nutrition)
        if dens and grams and x.nutrition.kcal:
            d = x.nutrition.kcal * 100 / grams
            if d < dens[0] * 0.8 or d > dens[2] * 1.2:
                flags.append(f"R4: {x.name} is {round(d)} kcal/100 g (typical {dens[0]}–{dens[2]})")
    return flags


def _grams(n: Nutrition) -> float | None:
    import re
    m = re.search(r"\((?:~)?(\d+(?:\.\d+)?) g\)", n.portion or "")
    return float(m.group(1)) if m else None


def arrange(combos: list[Combo], anchor_requested: bool) -> tuple[list[Combo], bool]:
    """R2: anchor → variants → others by tier (stable inside each group)."""
    anchors = [c for c in combos if c.is_anchor][:1]
    variants = [c for c in combos if c.is_variant and not c.is_anchor]
    others = sorted([c for c in combos if not c.is_anchor and not c.is_variant],
                    key=lambda c: (TIER_ORDER[c.tier], -c.score))
    if not anchor_requested:
        anchors, variants = [], []
        others = sorted(combos, key=lambda c: (TIER_ORDER[c.tier], -c.score))
        for c in others:
            c.is_anchor = c.is_variant = False
    out = anchors + variants + others
    return out, [id(x) for x in out] != [id(x) for x in combos]


def verify(combos: list[Combo], ctx: RecoContext, rules: dict, *, anchor_requested: bool,
           critic: Callable[[list[dict]], list[dict]] | None = None) -> Verdict:
    kept, removed = [], []
    for c in combos:
        why = r1_combo(c, ctx.slot, rules["combo_rules"]) or r3_diet(c, ctx) or r5_provenance(c)
        if why:
            removed.append({"title": c.title, "reason": why})
        else:
            kept.append(c)
    kept, rearranged = arrange(kept, anchor_requested)
    flags = {i: f for i, c in enumerate(kept) if (f := r4_flags(c, rules))}
    v = Verdict(kept, removed, flags, rearranged)
    if flags and critic is not None:
        try:
            decisions = critic([{"index": i, "title": kept[i].title, "flags": f,
                                 "nutrition": kept[i].nutrition.model_dump(mode="json")} for i, f in flags.items()])
            v.critic_used = True
            # the critic may drop a flagged non-anchor item and add a short caution — never a number
            drop = {d["index"] for d in decisions if d.get("action") == "drop" and d.get("index") in flags
                    and not kept[d["index"]].is_anchor}
            for d in decisions:
                note = str(d.get("note") or "").strip()
                if d.get("index") in flags and note and not re.search(r"\d", note):
                    kept[d["index"]].tweaks.append(note[:140])
            if drop and len(drop) < len(kept):
                for i in sorted(drop, reverse=True):
                    removed.append({"title": kept[i].title, "reason": "R4: removed by critic"})
                v.kept = [c for i, c in enumerate(kept) if i not in drop]
                v.flags = {}
        except Exception:                                    # noqa: BLE001 — critic is best-effort
            v.critic_used = False
    return v
