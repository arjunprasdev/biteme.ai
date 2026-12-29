"""B4 actions: recommend_meals, make_it_fit, compare, what_if, explain_dish (read)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from app.services.personal.region import source_chip
from app.actions.handlers.common import resolver, user_region_key
from app.actions.registry import ActionArgs, ActionResult, Conflict, action
from app.db.repos.food_graph import FoodGraphRepo
from app.domain.contracts import Component, RecoItemCard
from app.domain.vocab import Slot
from app.services import intake_v3 as intake
from app.services.nutrition.classify import classify
from app.services.nutrition.rules import load_rules
from app.services.reco import service
from app.services.reco.combine import combine, scale
from app.services.reco.constraints import violation
from app.services.reco.context import build_context
from app.services.reco.engine import RecoEngine, _prov, catalog_candidates
from app.services.reco.scoring import score, tier_of
from app.tasks.log_draft import parse_parts
from app.tasks.runner import TaskRunner

NUTRIENTS = ("kcal", "protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g", "sodium_mg", "sfa_g")


def _chip(n, conn=None, region_key: str | None = None) -> dict:
    return source_chip(conn, n, region_key)                  # B8: place-aware label


# ---------------------------------------------------------------- recommend_meals
class RecommendArgs(ActionArgs):
    context: Literal["home", "restaurant"]
    anchor: str | None = Field(default=None, max_length=120)
    slot: Slot | None = None
    constraints: dict[str, Any] | None = None


@action("recommend_meals", RecommendArgs)
def recommend_meals(ctx, a: RecommendArgs) -> ActionResult:
    """Synchronous by default. With `Prefer: respond-async` (or from the assistant) it starts a
    home_reco / menu_rank task and returns {task_id, events_url} for a progressive SSE envelope."""
    inp = {"context": a.context, "anchor": a.anchor, "slot": a.slot, "constraints": a.constraints or {}}
    if ctx.prefer_async:
        kind = "menu_rank" if a.context == "restaurant" else "home_reco"
        t = TaskRunner.start(ctx.conn, kind=kind, user_id=ctx.user_id, input=inp, idempotency_key=ctx.idempotency_key)
        ctx.conn.commit()
        return ActionResult({"task_id": str(t["id"]), "status": t["status"], "events_url": f"/api/tasks/{t['id']}/events"})
    try:
        out = service.run(ctx.conn, ctx.user_id, context=a.context, anchor=a.anchor, slot=a.slot,
                          constraints=a.constraints, services=ctx.services)
    except service.NoMenu as e:
        raise Conflict(str(e), code="menu_not_ready") from None
    return ActionResult(out)


# ---------------------------------------------------------------- make_it_fit
class DishArgs(ActionArgs):
    dish: str = Field(min_length=1, max_length=120)


def _anchor_combo(ctx, dish: str):
    rules = load_rules(ctx.conn)
    rc = build_context(ctx.conn, ctx.user_id)
    eng = RecoEngine(ctx.conn, rc, resolver=resolver(ctx, ctx.conn), rules=rules)
    by, excluded = catalog_candidates(ctx.conn, rc)
    res = eng.recommend(by, excluded, anchor=dish)
    first = res.combos[0] if res.combos and res.combos[0].is_anchor else None
    return rc, first, res


@action("make_it_fit", DishArgs)
def make_it_fit(ctx, a: DishArgs) -> ActionResult:
    """Keeps the named dish and changes portions/sides until the combo fits the slot budget.
    Every number is recomputed by code (combine/scale) from the resolved components."""
    rc, combo, res = _anchor_combo(ctx, a.dish)
    if combo is None:
        return ActionResult({"dish": a.dish, "fits": False, "status": res.anchor_status,
                             "notes": res.disclaimers, "budget_kcal": round(rc.budget_kcal)})
    budget = rc.budget_kcal
    original = service.item_card(combo, 1, None)
    if combo.nutrition.kcal <= budget * 1.05:
        return ActionResult({"dish": a.dish, "fits": True, "budget_kcal": round(budget), "original": original,
                             "adjusted": None, "changes": []})
    parts = [(r, c, 1.0) for r, c in combo.components]
    changes: list[str] = []

    def total(ps):
        return sum(c.nutrition.kcal * f for _, c, f in ps)
    if total(parts) > budget * 1.05:
        kept = [p for i, p in enumerate(parts) if i == 0 or p[0] in ("main", "carb_base")]
        if len(kept) < len(parts):
            changes.append("skip the " + ", ".join(c.name.lower() for r, c, _ in parts if (r, c, 1.0) not in kept))
            parts = kept
    if total(parts) > budget * 1.05:
        parts2 = [(r, c, 0.5 if r == "carb_base" else f) for r, c, f in parts]
        if parts2 != parts:
            changes.append("have half the " + ", ".join(c.name.lower() for r, c, _ in parts if r == "carb_base"))
            parts = parts2
    if total(parts) > budget * 1.05:
        rest = total(parts[1:])
        main_k = parts[0][1].nutrition.kcal
        f = max(0.5, min(1.0, int(((budget - rest) / main_k) * 4) / 4)) if main_k else 1.0
        if f < 1.0:
            changes.append(f"have {_frac(f)} portion of {parts[0][1].name.lower()}")
            parts[0] = (parts[0][0], parts[0][1], f)
    comps = [Component(name=c.name, role=r, food_id=c.food_id,
                       nutrition=scale(c.nutrition, f, f"{_frac(f)} × {c.name}") if f != 1 else c.nutrition)
             for r, c, f in parts]
    n = combine([x.nutrition for x in comps], portion=" + ".join(x.nutrition.portion or x.name for x in comps))
    s, reasons = score(n, budget, rc.goal_type)
    adjusted = RecoItemCard(title=" + ".join(x.name for x in comps), tier=tier_of(s, n.kcal, budget), rank=1,
                            is_anchor=True, components=comps, nutrition=n, reasons=reasons[:3],
                            tweaks=[c.capitalize() for c in changes][:3]).model_dump(mode="json")
    return ActionResult({"dish": a.dish, "fits": n.kcal <= budget * 1.05, "budget_kcal": round(budget),
                         "original": original, "adjusted": adjusted, "changes": changes})


def _frac(f: float) -> str:
    return {0.5: "½", 0.75: "¾", 0.25: "¼"}.get(round(f, 2), f"{f:g}")


# ---------------------------------------------------------------- compare
class CompareArgs(ActionArgs):
    a: str = Field(min_length=1, max_length=120)
    b: str = Field(min_length=1, max_length=120)


@action("compare", CompareArgs)
def compare(ctx, a: CompareArgs) -> ActionResult:
    rc = build_context(ctx.conn, ctx.user_id)
    r = resolver(ctx, ctx.conn)
    out = []
    for dish in (a.a, a.b):
        n = r.resolve(dish, None, None, rc.region_key).nutrition
        cls = classify(dish)
        why = violation(dish, cls.family, diet_pref=rc.diet_pref, allergies=rc.allergies, avoided=rc.avoided)
        sc, reasons = score(n, rc.budget_kcal, rc.goal_type)
        out.append({"dish": dish, "nutrition": n.model_dump(mode="json"), "score": sc, "reasons": reasons[:2],
                    "fits_budget": n.kcal <= rc.budget_kcal * 1.05, "excluded_reason": why, "card": _chip(n, ctx.conn, rc.region_key)})
    ok = [x for x in out if not x["excluded_reason"]]
    better = max(ok, key=lambda x: x["score"])["dish"] if ok else None
    if len(ok) == 2 and abs(ok[0]["score"] - ok[1]["score"]) < 0.02:
        better = None                                   # too close to call — say so instead of guessing
    return ActionResult({"items": out, "better": better, "budget_kcal": round(rc.budget_kcal), "slot": rc.slot})


# ---------------------------------------------------------------- what_if
class WhatIfArgs(ActionArgs):
    items: list[str] = Field(min_length=1, max_length=12)


@action("what_if", WhatIfArgs)
def what_if(ctx, a: WhatIfArgs) -> ActionResult:
    rc = build_context(ctx.conn, ctx.user_id)
    r = resolver(ctx, ctx.conn)
    region = user_region_key(ctx.conn, ctx.user_id)
    rows, parts = [], []
    for text in a.items:
        for p in parse_parts(text)[:4]:
            n = r.resolve(p["dish"], p["portion"], None, region).nutrition
            parts.append(n)
            rows.append({"dish": p["dish"], "portion": n.portion, "nutrition": n.model_dump(mode="json")})
    if not parts:
        raise Conflict("no food found in that", code="nothing_to_add")
    add = combine(parts)
    after = {k: round(rc.eaten.get(k, 0.0) + (getattr(add, k) or 0.0), 1) for k in NUTRIENTS}
    remaining = {k: round(rc.targets[k] - after.get(k, 0.0), 1) for k in rc.targets if k in after}
    over = [k for k, v in remaining.items() if v < 0]
    return ActionResult({"items": rows, "added": add.model_dump(mode="json"), "totals_after": after,
                         "remaining_after": remaining, "over_targets": over, "slot_budget_kcal": round(rc.budget_kcal),
                         "fits_slot": (add.kcal or 0) <= rc.budget_kcal * 1.05})


# ---------------------------------------------------------------- explain_dish
@action("explain_dish", DishArgs)
def explain_dish(ctx, a: DishArgs) -> ActionResult:
    """Facts only (classification, recipe lines from INDB/FNDDS, nutrition with sources). The orchestrator
    may phrase them; it never adds numbers."""
    rc = build_context(ctx.conn, ctx.user_id)
    res = resolver(ctx, ctx.conn).resolve(a.dish, None, None, rc.region_key)
    cls = classify(a.dish)
    ingredients, src = [], None
    if res.food_id:
        repo = FoodGraphRepo(ctx.conn)
        rec = repo.active_recipe(res.food_id)
        if rec and rec.get("lines"):
            ingredients = [{"name": l["raw_name"], "grams": float(l["grams_raw"])} for l in rec["lines"]]
            src = f"{rec['origin']} recipe"
        else:
            rows = ctx.conn.execute("""select ingredient, grams from public.food_ingredients where food_id = %s
                                       order by grams desc nulls last""", (res.food_id,)).fetchall()
            ingredients = [{"name": r["ingredient"], "grams": float(r["grams"]) if r["grams"] is not None else None}
                           for r in rows]
            src = "INDB recipe lines" if rows else None
    why = violation(a.dish, cls.family, diet_pref=rc.diet_pref, allergies=rc.allergies, avoided=rc.avoided,
                    ingredients=[i["name"] for i in ingredients])
    return ActionResult({"dish": a.dish, "family": cls.family, "role": cls.role, "cuisine": cls.cuisine,
                         "ingredients": ingredients, "ingredients_source": src, "matched_food_id": res.food_id,
                         "nutrition": res.nutrition.model_dump(mode="json"), "card": _chip(res.nutrition, ctx.conn, rc.region_key),
                         "fits_your_diet": why is None, "diet_note": why,
                         "recipe_known": bool(ingredients)})
