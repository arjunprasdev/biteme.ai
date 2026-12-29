"""Deterministic scoring + tiers (code decides numbers, filters and ranking).

MERGE: v1 has a deterministic ranker (ARCHITECTURE 2). It was not available while building B4, so this
scorer is a documented re-implementation with the same inputs (budget fit, goal macros, provenance
confidence). Keep whichever is better after comparing on evals/reco_rules.py; the tier thresholds and the
`context_fit` stub (filled in B8) are the contract.
"""
from __future__ import annotations

from app.domain.contracts import Nutrition

TIER_BEST, TIER_BETTER = 0.78, 0.62
GOAL_PROTEIN_SHARE = {"gain_muscle": 0.25, "lose_weight": 0.22, "manage_diabetes": 0.2}


W_REGION = 0.10           # B8: graded region prior (was a 0.05 yes/no state match in B4)
W_CONTEXT = 0.08          # B8: context_fit (habits in this context + stated likes); a feature, never a filter


def score(n: Nutrition, budget: float, goal: str | None, *, region_match: bool = False,
          region_fit: float | None = None, context_fit: float = 0.0,
          context_evidence: str | None = None) -> tuple[float, list[str]]:
    """Returns (score 0..1, reasons). Reasons quote only computed numbers / stored evidence counts."""
    rf = (1.0 if region_match else 0.0) if region_fit is None else max(0.0, min(1.0, region_fit))
    reasons: list[str] = []
    k = n.kcal or 0.0
    over = max(0.0, k - budget)
    under = max(0.0, budget - k)
    kcal_fit = max(0.0, 1.0 - (over / budget) * 1.6 - (under / budget) * 0.6)
    if over <= budget * 0.05:
        reasons.append(f"{round(k)} kcal fits your ~{round(budget)} kcal budget")
    else:
        reasons.append(f"{round(k)} kcal is about {round(over)} kcal over your budget")
    prot = 0.5
    if n.protein_g is not None and k > 0:
        share = n.protein_g * 4 / k
        want = GOAL_PROTEIN_SHARE.get(goal or "", 0.18)
        prot = min(1.0, share / want)
        if prot >= 0.9:
            reasons.append(f"{round(n.protein_g)} g protein")
    fib = 0.5 if n.fibre_g is None else min(1.0, n.fibre_g / 8.0)
    if n.fibre_g is not None and n.fibre_g >= 6:
        reasons.append(f"{round(n.fibre_g)} g fibre")
    sod = 0.6 if n.sodium_mg is None else max(0.0, 1.0 - max(0.0, n.sodium_mg - 600) / 1400)
    carb_pen = 0.0
    if goal == "manage_diabetes" and n.carbs_g is not None and k > 0 and n.carbs_g * 4 / k > 0.55:
        carb_pen = 0.1
    w = {"kcal": 0.45, "prot": 0.2, "fib": 0.1, "sod": 0.05, "conf": 0.15, "reg": W_REGION}
    if goal == "lose_weight":
        w.update(kcal=0.55, prot=0.15, conf=0.1)
    if goal == "heart_health":
        w.update(sod=0.15, kcal=0.4, prot=0.1)
    if goal == "gain_muscle":
        w.update(prot=0.3, kcal=0.35)
    s = (w["kcal"] * kcal_fit + w["prot"] * prot + w["fib"] * fib + w["sod"] * sod + w["conf"] * n.confidence
         + w["reg"] * rf) / sum(w.values())
    s = max(0.0, min(1.0, s - carb_pen + W_CONTEXT * max(0.0, min(1.0, context_fit))))
    if rf >= 1.0:
        reasons.append("popular where you are")
    if context_evidence and context_fit > 0:
        reasons.append(context_evidence)
    return round(s, 4), reasons


def tier_of(s: float, kcal: float | None = None, budget: float | None = None) -> str:
    """'best' also requires fitting the budget (≤ +5 %); a combo over budget is at most 'better'."""
    over = kcal is not None and budget is not None and kcal > budget * 1.05
    if s >= TIER_BEST and not over:
        return "best"
    return "better" if s >= TIER_BETTER else "good"


TIER_ORDER = {"best": 0, "better": 1, "good": 2}
