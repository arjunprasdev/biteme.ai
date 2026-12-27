"""Best / Better / Good engine (ARCHITECTURE.md §6). Shared by restaurant and home flows."""
import logging
import re

from app.core.config import get_settings
from app.domain.models import UserContext
from app.providers import decisions, llm

log = logging.getLogger(__name__)

NONVEG = r"chicken|mutton|fish|prawn|shrimp|crab|keema|lamb|beef|pork|meat|kebab|tikka masala chicken|egg|omelette|anda"
DAIRY = r"paneer|curd|dahi|ghee|butter|cream|cheese|milk|lassi|raita|kheer|malai|makhani|khoya|mawa"
JAIN_X = r"onion|garlic|potato|aloo|carrot|beetroot|radish|ginger"
FRIED = r"fried|fry|pakora|pakoda|bhatura|bhature|puri|poori|samosa|vada|wada|crispy|65|manchurian|tempura|bonda|bajji|kachori"
ALLERGEN_SYNONYMS = {"peanut": "peanut|groundnut|moongphali", "dairy": DAIRY, "gluten": "wheat|maida|naan|roti|bread|kulcha|paratha",
                     "nuts": "cashew|kaju|almond|badam|pista|walnut|peanut", "soy": "soy|soya", "egg": "egg|anda|omelette",
                     "shellfish": "prawn|shrimp|crab|lobster", "sesame": "sesame|til"}


def _text(c: dict) -> str:
    return " ".join(str(c.get(k) or "") for k in ("name", "name_original", "description", "cooking_method")).lower()


def hard_filter(c: dict, ctx: UserContext) -> str | None:
    t = _text(c)
    nonveg = c.get("veg") is False or (c.get("veg") is None and re.search(NONVEG, t))
    if ctx.diet in ("veg", "vegan", "jain") and nonveg:
        return "Not vegetarian"
    if ctx.diet == "eggetarian" and nonveg and not re.search(r"egg|anda|omelette", t):
        return "Contains meat or fish"
    if ctx.diet == "vegan" and re.search(DAIRY, t):
        return "Contains dairy"
    if ctx.diet == "jain" and re.search(JAIN_X, t):
        return "Has onion, garlic or root vegetables"
    for a in ctx.allergies:
        pat = ALLERGEN_SYNONYMS.get(a.lower().strip(), re.escape(a.lower().strip()))
        if pat and re.search(pat, t):
            return f"May contain {a}"
    for d in ctx.dislikes:
        if d.strip() and d.lower().strip() in t:
            return f"You said you don't like {d}"
    n = c["nutrition"]
    if ctx.goal_type == "weight_loss" and n["kcal_low"] > 1.5 * max(ctx.remaining["kcal"], 1):
        return "Far above what's left in today's budget"
    return None


def _mid(n: dict) -> float:
    return (n["kcal_low"] + n["kcal_high"]) / 2


def budget_fit(n: dict, budget: float) -> float:
    k = n["kcal_high"]
    if k <= budget:
        return 1.0
    return max(0.0, 1 - (k - budget) / (0.5 * budget))


def gap_fit(n: dict, ctx: UserContext) -> float:
    if ctx.goal_type == "diabetes_aware":
        return min((n.get("fiber_g") or 0) / 8, 1.0)
    need = max(ctx.meal_budget.get("protein_g", 20), 10)
    return min((n.get("protein_g") or 0) / need, 1.0)


def habit_affinity(c: dict, ctx: UserContext) -> float:
    h, t, s = ctx.habits, _text(c), 0.5
    if c.get("food_id") and c["food_id"] in h.get("liked_food_ids", []):
        s += 0.25
    if re.search(FRIED, t) and h.get("fried_share_7d", 0) > 0.3:
        s -= 0.2
    if h.get("weekday_overshoot_today", 1) > 1.1 and _mid(c["nutrition"]) > ctx.meal_budget["kcal"]:
        s -= 0.15
    return min(max(s, 0.0), 1.0)


CONF = {"declared": 1.0, "user": 0.9, "reference": 0.85, "estimated": 0.6}


def adjustments(c: dict, ctx: UserContext) -> list[str]:
    t, n, out = _text(c), c["nutrition"], []
    if re.search(FRIED, t):
        out.append("Ask if it can be grilled or tandoori-style instead of fried")
    if re.search(r"butter|makhani|malai|cream|korma|shahi", t):
        out.append("Ask for less butter and cream")
    if re.search(r"\bnaan\b|kulcha", t):
        out.append("Pick tandoori roti instead of naan")
    if n["kcal_low"] > ctx.meal_budget["kcal"]:
        out.append("Share it or take half, and add a salad")
    if ctx.goal_type in ("high_protein", "muscle_gain") and (n.get("protein_g") or 0) < 15:
        out.append("Add a side of dal, curd or paneer for protein")
    return out[:2]


def _goal_label(ctx: UserContext) -> str:
    return {"weight_loss": "lose weight", "muscle_gain": "build muscle", "maintain": "maintain weight",
            "diabetes_aware": "keep blood sugar steady", "high_protein": "eat more protein"}.get(ctx.goal_type or "", "eat balanced")


def _prism_fit(cands: list[dict], ctx: UserContext) -> tuple[dict[str, float], str | None]:
    state = {"user": {"goal": _goal_label(ctx), "diet": ctx.diet, "meal": ctx.meal_slot,
                      "meal_budget_kcal": ctx.meal_budget["kcal"], "meal_protein_target_g": ctx.meal_budget["protein_g"],
                      "kcal_left_today": ctx.remaining["kcal"]},
             "dishes": [{"id": c["id"], "name": c["name"], "cooking": c.get("cooking_method"),
                         "kcal_range": [c["nutrition"]["kcal_low"], c["nutrition"]["kcal_high"]],
                         "protein_g": c["nutrition"].get("protein_g"), "fat_g": c["nutrition"].get("fat_g"),
                         "fiber_g": c["nutrition"].get("fiber_g")} for c in cands]}
    qs = {f"fit_{i}": decisions.yes_no(f"Is dish {c['id']} ({c['name']}) a good choice for this user's goal "
                                       f"({_goal_label(ctx)}) for this {ctx.meal_slot}?") for i, c in enumerate(cands)}
    if len(cands) >= 2:
        qs["best_pick"] = decisions.choice("Which single dish is the best choice for this user right now?",
                                           {f"d{i}": c["name"] for i, c in enumerate(cands)})
    ans = decisions.decide(state, qs)
    fit = {c["id"]: float(ans.get(f"fit_{i}", {}).get("noul") or 0) for i, c in enumerate(cands)}
    best = ans.get("best_pick", {}).get("choice")
    return fit, (cands[int(best[1:])]["id"] if best and best.startswith("d") else None)


def _explain(items: list[dict], ctx: UserContext) -> None:
    top = [i for i in items if i["bucket"] in ("best", "better")]
    if not top:
        return
    payload = [{"id": i["id"], "name": i["name"], "kcal": [i["nutrition"]["kcal_low"], i["nutrition"]["kcal_high"]],
                "protein_g": i["nutrition"].get("protein_g"), "scores": i["breakdown"]} for i in top]
    try:
        data = llm.chat_json(
            f"Write ONE short friendly sentence (max 16 words) per dish explaining why it suits a user who wants to "
            f"{_goal_label(ctx)} with a {int(ctx.meal_budget['kcal'])} kcal {ctx.meal_slot} budget. Use only the numbers "
            "given. Return {\"reasons\":{\"<id>\":\"...\"}}", str(payload), temperature=0.4, max_tokens=900)
        reasons = data.get("reasons", {})
    except Exception as e:  # noqa: BLE001
        log.warning("explain failed: %s", e)
        reasons = {}
    for i in top:
        i["reason"] = reasons.get(i["id"]) or _template_reason(i, ctx)


def _template_reason(i: dict, ctx: UserContext) -> str:
    n = i["nutrition"]
    bits = []
    if i["breakdown"].get("budget_fit", 0) >= 1:
        bits.append(f"fits your {int(ctx.meal_budget['kcal'])} kcal {ctx.meal_slot}")
    if (n.get("protein_g") or 0) >= 15:
        bits.append(f"about {round(n['protein_g'])} g protein")
    return ("Good pick: " + " and ".join(bits)) if bits else "A lighter option on this menu"


def rank(cands: list[dict], ctx: UserContext) -> tuple[list[dict], bool]:
    """cands: {id, name, nutrition(dict), veg?, cooking_method?, description?, food_id?, menu_item_id?}.
    Returns (items with bucket/rank/score/breakdown/reason/adjustments, relative_best)."""
    s = get_settings()
    out, eligible = [], []
    for c in cands:
        reason = hard_filter(c, ctx)
        if reason:
            out.append({**c, "bucket": "excluded", "score": 0.0, "breakdown": {}, "excluded_reason": reason})
        else:
            eligible.append(c)
    eligible = eligible[: s.max_menu_items_ranked]

    try:
        fit, best_id = _prism_fit(eligible, ctx) if eligible else ({}, None)
        prism_ok = True
    except Exception as e:  # noqa: BLE001
        log.warning("prism ranking failed, deterministic fallback: %s", e)
        fit, best_id, prism_ok = {}, None, False

    for c in eligible:
        n = c["nutrition"]
        bd = {"budget_fit": round(budget_fit(n, ctx.meal_budget["kcal"]), 3), "gap_fit": round(gap_fit(n, ctx), 3),
              "habit": round(habit_affinity(c, ctx), 3), "confidence": CONF.get(n["tier"], 0.6)}
        rich = 0.7 if re.search(FRIED + r"|butter|makhani|malai|cream|naan", _text(c)) else 1.0
        bd["goal_fit"] = round(fit.get(c["id"], rich * (bd["budget_fit"] + bd["gap_fit"]) / 2), 3)
        score = (s.w_goal_fit * bd["goal_fit"] + s.w_budget_fit * bd["budget_fit"] + s.w_gap_fit * bd["gap_fit"]
                 + s.w_habit * bd["habit"] + s.w_confidence * bd["confidence"])
        if c["id"] == best_id:
            score += 0.03  # Prism's overall pick breaks ties
        bd["prism"] = 1.0 if prism_ok else 0.0
        out.append({**c, "score": round(min(score, 1.0), 3), "breakdown": bd, "adjustments": adjustments(c, ctx)})

    ranked = sorted([o for o in out if o.get("bucket") != "excluded"], key=lambda o: -o["score"])
    caps = {"best": (3, s.t_best), "better": (5, s.t_better), "good": (7, s.t_good)}
    counts = {"best": 0, "better": 0, "good": 0}
    for o in ranked:  # descending score, so higher buckets fill first
        o["bucket"] = "others"
        for b, (cap, th) in caps.items():
            if counts[b] < cap and o["score"] >= th:
                o["bucket"] = b
                counts[b] += 1
                break
    relative_best = bool(ranked) and counts["best"] == 0
    if relative_best:
        ranked[0]["bucket"] = "best"  # "best available here"

    excluded = [o for o in out if o.get("bucket") == "excluded"]
    final = ranked + excluded
    for r, o in enumerate(final, start=1):
        o["rank"] = r
    _explain(final, ctx)
    return final, relative_best
