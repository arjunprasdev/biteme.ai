"""Recommendation v3: meal composer + anchor arranger (home and restaurant).

Flow: candidates (catalog foods or menu items) → hard filters (diet/allergen/avoided) → compose combos
from meal_templates (main + carb_base + optional side, ≤ max_components) → resolve component nutrition
(B2 resolver; code computes) → combine → score → tier → arrange:

  * anchor requested ("I want teriyaki noodles"): the named dish's combo FIRST (is_anchor, even if its
    tier is lower), then up to 3 variants of the same family, then the others best → better → good;
  * no anchor: best → better → good.

Lone ingredients/condiments are never recommended; every item is a combo whose components carry roles.
The verifier (verifier.py) re-checks all of this before anything is shown.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from rapidfuzz import fuzz

from app.domain.contracts import Nutrition
from app.services.nutrition.classify import classify
from app.services.nutrition.resolver import NutritionResolver
from app.services.nutrition.rules import load_rules
from app.services.nutrition.text import has_phrase, norm
from app.services.personal.region import dish_fit, template_fit
from app.services.reco.combine import combine
from app.services.reco.constraints import violation
from app.services.reco.context import RecoContext
from app.services.reco.scoring import TIER_ORDER, score, tier_of

MATCH = 0.84
MAX_VARIANTS, MAX_OTHERS, MAX_ITEMS = 3, 5, 8
MIN_ITEMS = 6
PER_FAMILY = 4                       # catalog foods considered per family
CURRY_FAMILIES = {"dal", "veg_curry", "paneer_curry", "chicken_dish", "meat_dish", "fish_dish", "egg_dish"}
SNACK_PRIMARY = {"snack", "main"}
TEMPLATES_FILE = Path(__file__).resolve().parents[3] / "data" / "rules" / "meal_templates_v1.json"


@dataclass
class Candidate:
    name: str
    family: str | None
    role: str
    food_id: int | None = None
    diet: str | None = None
    region_states: list[str] = field(default_factory=list)
    ingredients: list[str] = field(default_factory=list)
    nutrition: Nutrition | None = None          # menu items arrive resolved; catalog resolved lazily
    menu_ref: dict | None = None                # {menu_item_id?, page_no, price}
    veg_flag: str | None = None
    row: dict | None = None                     # foods row (catalog) — lets the resolver skip the name search


@dataclass
class Combo:
    components: list[tuple[str, Candidate]]     # (slot role, candidate)
    template: str | None
    is_anchor: bool = False
    is_variant: bool = False
    nutrition: Nutrition | None = None
    score: float = 0.0
    tier: str = "good"
    reasons: list[str] = field(default_factory=list)
    tweaks: list[str] = field(default_factory=list)
    region_fit: float = 0.0                     # B8: graded region prior (personal.region)
    context_fit: float = 0.0                    # B8: habits-in-context / stated likes
    context_evidence: str | None = None

    @property
    def region_match(self) -> bool:
        return self.region_fit >= 1.0

    @property
    def title(self) -> str:
        return " + ".join(c.name for _, c in self.components)

    @property
    def main(self) -> Candidate:
        return self.components[0][1]


@dataclass
class RecoResult:
    combos: list[Combo]
    excluded: list[dict[str, Any]]
    disclaimers: list[str]
    anchor: str | None
    anchor_status: str | None          # 'shown' | 'excluded' | 'not_a_meal' | 'not_on_menu' | None


def load_templates(conn) -> list[dict]:
    rows = conn.execute("select name, slots, cuisine, slot_of_day, region_states from public.meal_templates").fetchall()
    if rows:
        return [dict(r) for r in rows]
    return json.loads(TEMPLATES_FILE.read_text())["templates"]


# ---------------------------------------------------------------- candidates
def catalog_candidates(conn, ctx: RecoContext) -> tuple[dict[str | None, list[Candidate]], list[dict]]:
    """Foods with a family, grouped; hard-filtered. Returns (by_family, excluded)."""
    rows = conn.execute(
        """select f.*,
                  coalesce(array_agg(fi.ingredient_norm) filter (where fi.id is not null), '{}') as ingr
             from public.foods f left join public.food_ingredients fi on fi.food_id = f.id
            where f.family is not null and f.role is not null and f.role not in ('ingredient','condiment')
            group by f.id order by f.id""").fetchall()
    by: dict[str | None, list[Candidate]] = {}
    excluded: list[dict] = []
    for r in rows:
        c = Candidate(r["name"], r["family"], r["role"], r["id"], r["diet"], list(r["region_states"] or []),
                      list(r["ingr"] or []), row=r)
        why = _why(c, ctx)
        if why:
            excluded.append({"name": c.name, "reason": why})
            continue
        by.setdefault(c.family, []).append(c)
    region = ctx.region
    for fam, cs in by.items():          # B8: region prior first (state > country), then stable id order
        cs.sort(key=lambda c: (-dish_fit(region, region_states=c.region_states, source=(c.row or {}).get("source"),
                                         family=c.family), c.food_id or 0))
    return by, excluded


def menu_candidates(items: list[dict], ctx: RecoContext) -> tuple[dict[str | None, list[Candidate]], list[dict]]:
    by: dict[str | None, list[Candidate]] = {}
    excluded: list[dict] = []
    for it in items:
        cls = classify(it["name"])
        c = Candidate(it["name"], cls.family, cls.role, it.get("food_id"), None, [], [],
                      Nutrition.model_validate(it["nutrition"]) if it.get("nutrition") else None,
                      {"menu_item_id": it.get("menu_item_id"), "page_no": it.get("page_no"), "price": it.get("price")},
                      it.get("veg_flag"))
        if c.role in ("ingredient", "condiment"):
            continue
        why = _why(c, ctx)
        if why:
            excluded.append({"name": c.name, "reason": why})
            continue
        by.setdefault(c.family, []).append(c)
    return by, excluded


def _why(c: Candidate, ctx: RecoContext) -> str | None:
    return violation(c.name, c.family, diet_pref=ctx.diet_pref, allergies=ctx.allergies, avoided=ctx.avoided,
                     food_diet=c.diet, ingredients=c.ingredients, veg_flag=c.veg_flag)


# ---------------------------------------------------------------- engine
class RecoEngine:
    def __init__(self, conn, ctx: RecoContext, *, resolver: NutritionResolver | None = None,
                 rules: dict | None = None, on_item: Callable[[Combo], None] | None = None,
                 context_fit: Callable[[Combo], tuple[float, str | None]] | None = None):
        self.c, self.ctx = conn, ctx
        self.rules = rules or load_rules(conn)
        self.combo_rules = self.rules["combo_rules"]
        self.resolver = resolver or NutritionResolver(conn, rules=self.rules)
        self.templates = load_templates(conn)
        self.on_item = on_item
        self.context_fit = context_fit             # B8: personal.context_prefs.ContextFit

    # -- nutrition --
    def _nut(self, c: Candidate) -> Nutrition:
        if c.nutrition is None:
            res = None
            if c.row is not None and hasattr(self.resolver, "resolve_food"):
                res = self.resolver.resolve_food(c.row)
            if res is None:
                res = self.resolver.resolve(c.name, None, None, self.ctx.region_key)
            c.nutrition = res.nutrition
        return c.nutrition

    def _finish(self, combo: Combo) -> Combo:
        combo.nutrition = combine([self._nut(c) for _, c in combo.components],
                                  portion=" + ".join(f"1 × {c.name}" for _, c in combo.components))
        if self.context_fit is not None:
            combo.context_fit, combo.context_evidence = self.context_fit(combo)
        combo.score, combo.reasons = score(combo.nutrition, self.ctx.budget_kcal, self.ctx.goal_type,
                                           region_fit=combo.region_fit, context_fit=combo.context_fit,
                                           context_evidence=combo.context_evidence)
        combo.tier = tier_of(combo.score, combo.nutrition.kcal, self.ctx.budget_kcal)
        n = combo.nutrition
        if n.kcal > self.ctx.budget_kcal * 1.15:
            carb = next((c.name for r, c in combo.components if r == "carb_base"), None)
            combo.tweaks.append(f"Have half the {carb.lower()}" if carb else "Have a smaller portion")
        if (_prov(n)) == "estimate":
            combo.reasons.append("estimate — we'll refine it")
        return combo

    # -- composition --
    def _pick(self, by, family: str | None, hint: str | None, exclude: set) -> Candidate | None:
        pool = [c for c in by.get(family, []) if (c.food_id, c.name) not in exclude]
        if hint:
            hinted = [c for c in pool if has_phrase(norm(c.name), hint)]
            if hinted:
                return hinted[0]
        return pool[0] if pool else None

    def _fill(self, by, tpl: dict, main: Candidate, main_idx: int, *, menu: bool) -> Combo | None:
        comps: list[tuple[str, Candidate]] = []
        used = {(main.food_id, main.name)}
        kcal = self._nut(main).kcal
        for i, s in enumerate(tpl["slots"]):
            if i == main_idx:
                comps.append((s["role"], main))
                continue
            if s.get("optional") and any(x.family == s.get("family") for _, x in comps):
                continue                        # no second salad/soup as an optional add-on
            c = self._pick(by, s.get("family"), s.get("hint"), used)
            if c is None:
                if s.get("optional"):
                    continue
                if menu and s["role"] not in ("main",):
                    continue                    # restaurant: a menu may not have every companion
                return None
            if s["role"] in self.combo_rules["never_recommend"] or c.role in self.combo_rules["never_recommend"]:
                continue
            if s.get("optional") and kcal + self._nut(c).kcal > self.ctx.budget_kcal * 1.1:
                continue                        # optional slot dropped to fit the budget
            comps.append((s["role"], c))
            used.add((c.food_id, c.name))
            kcal += self._nut(c).kcal
        comps.sort(key=lambda rc: 0 if rc[1] is main else 1)
        comps = comps[: self.combo_rules["max_components"]]
        return Combo(comps, tpl["name"], region_fit=max(template_fit(self.ctx.region, tpl), self._dfit(main)))

    def _templates_for(self, family: str | None, *, any_slot: bool, primary_only: bool = False) -> list[tuple[dict, int]]:
        prim = SNACK_PRIMARY if self.ctx.slot == "snack" else {"main"}
        out = []
        for t in self.templates:
            if not any_slot and self.ctx.slot not in (t.get("slot_of_day") or []):
                continue
            for i, s in enumerate(t["slots"]):
                if s.get("family") == family and not s.get("optional") and (not primary_only or s["role"] in prim):
                    out.append((t, i))
                    break
        return out

    def _family_has_templates(self, family: str | None) -> bool:
        """True if some template uses this family as a required PRIMARY dish (not a side/optional add-on)."""
        return any(s.get("family") == family and not s.get("optional") and s["role"] in ("main", "carb_base")
                   for t in self.templates for s in t["slots"])

    def _combos_for(self, by, main: Candidate, *, menu: bool, any_slot: bool = False) -> list[Combo]:
        out = []
        for t, idx in self._templates_for(main.family, any_slot=any_slot, primary_only=not any_slot):
            if t["slots"][idx].get("hint") and not has_phrase(norm(main.name), t["slots"][idx]["hint"]):
                continue
            combo = self._fill(by, t, main, idx, menu=menu)
            if combo:
                out.append(combo)
        lone_ok = any_slot or menu or not self._family_has_templates(main.family)
        if not out and lone_ok and (main.role in ("main", "carb_base")
                                    or (self.ctx.slot == "snack" and main.role == "snack")):
            side = self._pick(by, "salad", None, {(main.food_id, main.name)}) if main.role == "main" else None
            comps = [(main.role, main)]
            if side and self._nut(main).kcal + self._nut(side).kcal <= self.ctx.budget_kcal * 1.1:
                comps.append(("side", side))
            out.append(Combo(comps, None, region_fit=self._dfit(main)))
        return out

    def _dfit(self, c: Candidate) -> float:
        return dish_fit(self.ctx.region, region_states=c.region_states, source=(c.row or {}).get("source"),
                        family=c.family)

    def _all_combos(self, by, *, menu: bool, skip_family: str | None = None) -> list[Combo]:
        combos = []
        seen_mains: set = set()
        primary_roles = SNACK_PRIMARY if self.ctx.slot == "snack" else {"main"}
        for fam, cands in by.items():
            if fam == skip_family:
                continue
            for c in cands[:PER_FAMILY]:
                if c.role not in primary_roles or (c.food_id, c.name) in seen_mains:
                    continue
                seen_mains.add((c.food_id, c.name))
                if menu:
                    combos.extend(self._combos_for(by, c, menu=True)[:1])
                else:
                    combos.extend(self._combos_for(by, c, menu=False)[:2])
        return combos

    def _pair_with_primary(self, by, a: Candidate) -> list[Combo]:
        """Anchor that is not a meal on its own (coffee, dessert, a side): pair it with the primary dish that
        best fits the remaining budget, so the user still gets a combo with their dish named first."""
        roles = ["snack", "main"] if self.ctx.slot == "snack" else ["main"]
        room = self.ctx.budget_kcal - self._nut(a).kcal
        best, gap = None, None
        for cands in sorted(by.values(), key=lambda cs: roles.index(cs[0].role) if cs and cs[0].role in roles else 9):
            for c in cands[:PER_FAMILY]:
                if c.role not in roles or norm(c.name) == norm(a.name):
                    continue
                if best is not None and roles.index(c.role) > roles.index(best.role):
                    continue
                g = abs(room - self._nut(c).kcal) + (1000 if self._nut(c).kcal > room else 0)
                if gap is None or g < gap:
                    best, gap = c, g
        if best is None:
            return [Combo([("main", a)], None)] if a.role in ("main", "carb_base") else []
        return [Combo([(a.role, a), ("snack" if best.role == "snack" else "main", best)], None)]

    @staticmethod
    def _dedupe(combos: list[Combo]) -> list[Combo]:
        seen, out = set(), []
        for c in combos:
            k = tuple(sorted(x.name.lower() for _, x in c.components))
            if k not in seen:
                seen.add(k)
                out.append(c)
        return out

    def _fill_minimum(self, by, combos: list[Combo]) -> list[Combo]:
        """Keep recommendation lists useful when a menu item cannot form a full template combo.

        Menu scans often contain standalone dishes with no matching side/base template. Those dishes
        are still valid recommendations, so use them as direct one-item combos until six options are
        available. Candidates have already passed diet/allergy/avoidance filtering in the caller.
        """
        if len(combos) >= MIN_ITEMS:
            return combos
        seen = {tuple(sorted(x.name.lower() for _, x in c.components)) for c in combos}
        for candidates in by.values():
            for candidate in candidates:
                if len(combos) >= MIN_ITEMS:
                    break
                if candidate.role in self.combo_rules["never_recommend"]:
                    continue
                key = (candidate.name.lower(),)
                if key in seen:
                    continue
                combo = self._finish(Combo([("main", candidate)], None, region_fit=self._dfit(candidate)))
                combos.append(combo)
                seen.add(key)
            if len(combos) >= MIN_ITEMS:
                break
        return combos

    # -- anchor --
    def _anchor_candidate(self, by, anchor: str, *, menu: bool) -> tuple[Candidate | None, str]:
        cls = classify(anchor)
        if cls.role in self.combo_rules["never_recommend"]:
            return None, "not_a_meal"
        q = norm(anchor)
        best, best_s = None, 0.0
        for cands in by.values():
            for c in cands:
                s = fuzz.token_sort_ratio(q, norm(c.name)) / 100
                if s > best_s:
                    best, best_s = c, s
        if best is not None and best_s >= MATCH:
            return best, "shown"
        if menu:
            return None, "not_on_menu"
        c = Candidate(anchor.strip().capitalize(), cls.family, cls.role)
        return c, "shown"

    def recommend(self, by, excluded: list[dict], *, anchor: str | None = None, menu: bool = False) -> RecoResult:
        disclaimers: list[str] = []
        anchor_status = None
        anchor_combos: list[Combo] = []
        variants: list[Combo] = []
        anchor_family = None
        if anchor:
            a, anchor_status = self._anchor_candidate(by, anchor, menu=menu)
            if a is not None:
                why = _why(a, self.ctx)
                if why:
                    anchor_status = "excluded"
                    excluded.append({"name": a.name, "reason": why})
                    disclaimers.append(f"{a.name} isn't shown: {why}.")
                    anchor_family = a.family          # still offer allowed dishes of the same kind first
                    a = None
            if anchor_status == "not_a_meal":
                disclaimers.append(f"'{anchor}' is an ingredient, not a meal — here are meals instead.")
            if anchor_status == "not_on_menu":
                disclaimers.append(f"'{anchor}' isn't on this menu — here are the closest options.")
            if a is not None:
                anchor_family = a.family
                ac = self._combos_for(by, a, menu=menu, any_slot=True)
                if not ac:
                    ac = self._pair_with_primary(by, a)
                ac = [self._finish(x) for x in ac]
                ac.sort(key=lambda x: -x.score)
                first = ac[0]
                first.is_anchor = True
                anchor_combos = [first]
                if self.on_item:
                    self.on_item(first)
            if anchor_family and anchor_status in ("shown", "excluded"):
                skip = norm(anchor_combos[0].main.name) if anchor_combos else None
                for v in [c for c in by.get(anchor_family, []) if norm(c.name) != skip][:PER_FAMILY]:
                    for x in self._combos_for(by, v, menu=menu, any_slot=True)[:1]:
                        x.is_variant = True
                        variants.append(self._finish(x))
                variants = self._dedupe(sorted(variants, key=lambda x: -x.score))[:MAX_VARIANTS]
                for v in variants:
                    if self.on_item:
                        self.on_item(v)
        others = [self._finish(x) for x in self._all_combos(by, menu=menu, skip_family=anchor_family)]
        others.sort(key=lambda x: (TIER_ORDER[x.tier], -x.score))
        combos = self._dedupe(anchor_combos + variants + others)
        combos = self._fill_minimum(by, combos)
        combos.sort(key=lambda x: (0 if x.is_anchor else 1 if x.is_variant else 2,
                                   TIER_ORDER[x.tier], -x.score))
        combos = combos[:MAX_ITEMS]
        if self.on_item:
            for x in combos[len(anchor_combos) + len(variants):]:
                self.on_item(x)
        if any(_prov(c.nutrition) == "estimate" for c in combos):
            disclaimers.append("Items marked 'estimate' use typical values for that kind of dish.")
        if self.ctx.assumed_target:
            disclaimers.append("No calorie target set — using 2,000 kcal/day until you set a goal.")
        return RecoResult(combos, excluded, disclaimers, anchor, anchor_status)


def _prov(n: Nutrition) -> str:
    return n.provenance if isinstance(n.provenance, str) else n.provenance.value
