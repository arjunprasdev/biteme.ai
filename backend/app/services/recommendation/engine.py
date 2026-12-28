"""Deterministic, explainable Best / Better / Good ranking shared by restaurant, home and voice flows.

The LLM never decides the ranking: it only parses inputs and phrases outputs. That keeps the
recommendation auditable ("why is this Best?") and stable for the same inputs."""
from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.models import Candidate, RecoItem, Tier
from app.services.nutrition.text import diet_ok, normalise

WEIGHTS = {
    #               fit  prot fibre sugar sodium sfa fried style carbs
    "lose_weight":     (3.0, 2.0, 1.0, 1.0, 0.5, 0.7, 1.0, 0.5, 0.3),
    "gain_muscle":     (1.5, 3.5, 0.5, 0.5, 0.3, 0.5, 0.6, 0.3, 0.0),
    "manage_diabetes": (2.0, 1.5, 2.0, 3.0, 0.5, 0.7, 0.8, 0.5, 1.5),
    "heart_health":    (2.0, 1.0, 1.5, 0.7, 2.5, 2.0, 1.5, 0.7, 0.2),
    "maintain":        (2.0, 1.5, 1.0, 1.0, 1.0, 1.0, 1.0, 0.5, 0.2),
    "eat_balanced":    (2.0, 1.5, 1.0, 1.0, 1.0, 1.0, 1.0, 0.5, 0.2),
}
NUDGE_BOOST = {"protein": (1, 1.0), "less_fried": (6, 1.0), "less_sugar": (3, 1.0), "less_salt": (4, 1.0)}
GOAL_WORD = {"lose_weight": "weight-loss", "gain_muscle": "muscle-gain", "manage_diabetes": "blood-sugar",
             "heart_health": "heart-health", "maintain": "maintenance", "eat_balanced": "balanced-eating"}
TIER_SIZE = 3


@dataclass
class RankInput:
    goal_type: str
    diet_pref: str
    allergies: list[str]
    targets: dict
    meal_budget_kcal: float
    slot: str
    nudges: list[str]
    mode: str  # restaurant | home
    avoided_foods: list[str] = field(default_factory=list)


def _clamp(x: float, lo: float = -2, hi: float = 1.5) -> float:
    return max(lo, min(hi, x))


def score(c: Candidate, ri: RankInput) -> tuple[float, dict]:
    n, B, t = c.nutrition, max(ri.meal_budget_kcal, 150), ri.targets
    w = list(WEIGHTS.get(ri.goal_type, WEIGHTS["eat_balanced"]))
    for nd in ri.nudges:
        if nd in NUDGE_BOOST:
            idx, boost = NUDGE_BOOST[nd]
            w[idx] += boost
    r = n.kcal / B
    over_pen = 1.0 if ri.goal_type == "gain_muscle" else 1.6
    f = {
        "fit": _clamp(1 - max(0, r - 1.05) * over_pen - max(0, 0.3 - r) * 1.2),
        "prot": min((n.protein_g * 4 / max(n.kcal, 1)) / 0.28, 1.2),
        "fibre": min(n.fibre_g / 8, 1.0),
        "sugar": -min(n.sugar_g / max(float(t.get("sugar_g", 25)) * 0.4, 1), 2),
        "sodium": -min(n.sodium_mg / max(float(t.get("sodium_mg", 2000)) * 0.4, 1), 2),
        "sfa": -min(n.sfa_g / 8, 2),
        "fried": -1.0 if "fried" in c.tags else 0.0,
        "style": (0.6 if {"grilled", "steamed"} & set(c.tags) else 0) - (0.5 if "creamy" in c.tags else 0),
        "carbs": -min(n.carbs_g / max(float(t.get("carbs_g", 250)) * 0.35, 1), 2),
    }
    keys = ("fit", "prot", "fibre", "sugar", "sodium", "sfa", "fried", "style", "carbs")
    total = sum(w[i] * f[k] for i, k in enumerate(keys)) - (1 - c.confidence) * 0.6
    return round(total, 3), f


def _allergen_hit(c: Candidate, allergies: list[str]) -> str | None:
    name = normalise(" ".join([c.name, *c.likely_ingredients]))
    for a in allergies:
        a2 = normalise(a)
        if a2 and a2 in name:
            return a
    return None


def reasons_for(c: Candidate, f: dict, ri: RankInput, tier: str) -> list[str]:
    n, B = c.nutrition, ri.meal_budget_kcal
    out: list[tuple[float, str]] = []
    if f["fit"] > 0.8:
        out.append((f["fit"] * 2, f"~{round(n.kcal)} kcal fits your {ri.slot} budget (~{round(B)})"))
    if f["prot"] > 0.7:
        out.append((f["prot"] * (2.5 if "protein" in ri.nudges or ri.goal_type == "gain_muscle" else 1.5),
                    f"{round(n.protein_g)} g protein" + (" — helps your protein gap" if "protein" in ri.nudges else "")))
    if f["fibre"] > 0.6:
        out.append((1.2, f"{round(n.fibre_g)} g fibre keeps you full"))
    if ri.goal_type == "manage_diabetes" and n.sugar_g < 6:
        out.append((1.6, "low sugar, gentler on blood sugar"))
    if ri.goal_type == "heart_health" and n.sodium_mg and n.sodium_mg < 500:
        out.append((1.6, "lower sodium"))
    if {"grilled", "steamed"} & set(c.tags):
        out.append((1.0, "grilled/steamed rather than fried"))
    out.sort(key=lambda x: -x[0])
    res = [s for _, s in out[:2]]
    if tier == "good":
        if n.kcal > B * 1.1:
            res.append(f"heavier (~{round(n.kcal)} kcal) — fine with the tweak below")
        elif "fried" in c.tags:
            res.append("fried — okay occasionally")
    if not res:
        res.append(f"~{round(n.kcal)} kcal, {round(n.protein_g)} g protein")
    return res


def tweaks_for(c: Candidate, ri: RankInput) -> list[str]:
    n, B, nm = c.nutrition, ri.meal_budget_kcal, normalise(c.name)
    tw: list[str] = []
    if n.kcal > B * 1.1:
        tw.append("Share it or have a half portion" if ri.mode == "restaurant" else "Serve a smaller katori and add salad")
    if "fried" in c.tags:
        tw.append("Pair with a salad or raita instead of a second fried side")
    if "creamy" in c.tags:
        tw.append("Ask for less butter/cream" if ri.mode == "restaurant" else "Swap cream for hung curd")
    if any(x in nm for x in ("naan", "kulcha", "bhatura")):
        tw.append("Choose tandoori roti over naan")
    if any(x in nm for x in ("biryani", "pulao", "fried rice")) and ri.goal_type in ("lose_weight", "manage_diabetes"):
        tw.append("Ask for extra raita, eat ¾ of the rice")
    if ri.mode == "home":
        if n.fat_g > 15:
            tw.append("Cook with 1 tsp oil per serving")
        if n.protein_g < 12 and ri.goal_type in ("gain_muscle", "lose_weight") or "protein" in ri.nudges and n.protein_g < 15:
            tw.append("Add a katori of dal, dahi or paneer for protein")
    elif "protein" in ri.nudges and n.protein_g < 15:
        tw.append("Add a side of dal, raita or a grilled starter for protein")
    return tw[:2]


def rank(cands: list[Candidate], ri: RankInput) -> tuple[dict[str, list[RecoItem]], list[dict]]:
    excluded: list[dict] = []
    scored: list[tuple[float, Candidate, dict]] = []
    seen: set[str] = set()
    for c in cands:
        key = normalise(c.name)
        if key in seen:
            continue
        seen.add(key)
        if c.nutrition.kcal <= 0:
            excluded.append({"name": c.name, "reason": "No nutrition data"})
            continue
        ingredients = normalise(" ".join([c.name, *c.likely_ingredients]))
        avoided = next((v for v in ri.avoided_foods if normalise(v) and f" {normalise(v)} " in f" {ingredients} "), None)
        if avoided:
            excluded.append({"name": c.name, "reason": f"You avoid {avoided}"})
            continue
        if not diet_ok(ri.diet_pref, c.diet, ingredients):
            excluded.append({"name": c.name, "reason": f"Not {ri.diet_pref}"})
            continue
        if (a := _allergen_hit(c, ri.allergies)):
            reason = f"May contain {a} (estimated recipe)" if c.provenance == "estimate" else f"Contains {a}"
            excluded.append({"name": c.name, "reason": reason})
            continue
        s, f = score(c, ri)
        scored.append((s, c, f))
    scored.sort(key=lambda x: -x[0])
    tiers: dict[str, list[RecoItem]] = {"best": [], "better": [], "good": []}
    labels: tuple[Tier, ...] = ("best", "better", "good")
    for i, (s, c, f) in enumerate(scored[: TIER_SIZE * 3]):
        tier = labels[min(i // TIER_SIZE, 2)]
        tiers[tier].append(RecoItem(matched_name=c.matched_name, tier=tier, rank=len(tiers[tier]) + 1, name=c.name, food_id=c.food_id,
                                    menu_item_id=c.menu_item_id, nutrition=c.nutrition, provenance=c.provenance,
                                    confidence=c.confidence, serving_desc=c.serving_desc,
                                    reasons=reasons_for(c, f, ri, tier), tweaks=tweaks_for(c, ri), score=s,
                                    price=c.price))
    return tiers, excluded
