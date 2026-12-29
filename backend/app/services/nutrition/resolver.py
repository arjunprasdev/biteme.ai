"""Nutrition Resolver (B2) — no LLM anywhere on this path.

Ladder (first rung that yields a value wins):
  cache → declared (menu/label panel passed by caller) → product (USDA Branded / chain, region-scoped)
  → dish reference (INDB published values, else FNDDS published, else computed from its active recipe)
  → estimate (family prior from nutrition_rules; provisional).
B6: the research agent adds records BEHIND these rungs instead of new code paths — a verified brand/chain panel
becomes a `products` row (product rung → provenance web_published) and a derived recipe becomes a
foods(source='derived') row with an active recipes(origin='derived') (dish rung → computed → provenance
derived). So declared → product(usda/web_published) → indb/usda dish → derived → estimate, and every number is
still computed here. `on_provisional(res, query)` (optional) is called for estimates so the caller can start
the background upgrade (app.services.research.upgrade) — never on the user-waiting path.

Every result carries provenance, sources, confidence, a range and status, and is cached in
nutrition_resolutions keyed by sha256(dish | portion | place | region_key | rules version).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Callable

from rapidfuzz import fuzz

from app.db.repos.food_graph import FoodGraphRepo
from app.domain.contracts import Nutrition, SourceRef
from app.services.nutrition.classify import classify
from app.services.nutrition.compute import Line, atwater_kcal, band, choose_source, compute_lines, per_portion
from app.services.nutrition.portions import Portion, parse_portion
from app.services.nutrition.rules import NUTRIENTS, family_value, load_rules, rules_version
from app.services.personal.region import preferred_datasets
from app.services.nutrition.text import norm

MATCH_THRESHOLD = 0.84          # same acceptance as v1 matcher.best_match (RapidFuzz token-sort)
MIN_RECIPE_COVERAGE = 0.85      # share of raw grams with composition data before a computed value is trusted
_V1_COLS = {"kcal": "kcal", "protein_g": "protein", "carbs_g": "carbs", "fat_g": "fat", "fibre_g": "fibre",
            "sugar_g": "sugar", "sodium_mg": "sodium", "sfa_g": "sfa"}


@dataclass
class Resolution:
    nutrition: Nutrition
    rung: str                                   # cache|declared|product|indb|usda|recipe|estimate
    food_id: int | None = None
    product_id: int | None = None
    recipe_id: int | None = None
    resolution_id: int | None = None
    portion: Portion | None = None
    chain: list[dict] = field(default_factory=list)
    match_score: float | None = None
    from_cache: bool = False
    upgrade: dict | None = None                 # B6: {task_id, events_url, status} when an upgrade is pending


def key_hash(dish: str, portion: str | None, place: str | None, region_key: str | None, rv: str) -> str:
    raw = "|".join([norm(dish), norm(portion), norm(place), (region_key or "").upper(), rv])
    return hashlib.sha256(raw.encode()).hexdigest()


def _food_point(food: dict, suffix: str) -> dict[str, float | None]:
    return {k: (float(food[f"{c}_{suffix}"]) if food.get(f"{c}_{suffix}") is not None else None)
            for k, c in _V1_COLS.items()}


def _src(row: dict | None, fallback_title: str) -> list[SourceRef]:
    if not row:
        return [SourceRef(title=fallback_title)]
    return [SourceRef(source_id=row.get("id"), title=row.get("title") or fallback_title, url=row.get("url"),
                      attribution=row.get("attribution"), publisher=row.get("publisher"))]


def _rng(lo: dict, hi: dict) -> dict[str, tuple[float, float]]:
    return {k: (lo[k], hi[k]) for k in NUTRIENTS if lo.get(k) is not None and hi.get(k) is not None}


class NutritionResolver:
    def __init__(self, conn, *, rules: dict | None = None,
                 reranker: Callable[[str, dict], float] | None = None, embedder: Any = None,
                 on_provisional: Callable[["Resolution", dict], dict | None] | None = None):
        """embedder (optional, B2 hybrid search): object with embed_query(text) -> list[float]. Semantic
        neighbours are used ONLY to pick a family for unmatched dishes (better estimate priors) — never to
        borrow another dish's numbers, so 'teriyaki noodles' is never labelled with 'hakka noodles' values."""
        self.c = conn
        self.embedder = embedder
        self.repo = FoodGraphRepo(conn)
        self.rules = rules or load_rules(conn)
        self.rv = rules_version(self.rules)
        self.rerank = reranker or self._rerank
        self.on_provisional = on_provisional

    # ---------- public ----------
    def resolve(self, dish: str, portion: str | None = None, place: str | None = None,
                region_key: str | None = None, *, declared: dict | None = None, use_cache: bool = True,
                persist: bool = True) -> Resolution:
        """declared: {'kcal': 520, ... , 'source': {'title': 'Menu: Cafe X', 'url': ...}} from a menu/label."""
        kh = key_hash(dish, portion, place, region_key, self.rv)
        query = {"dish": dish, "portion": portion, "place": place, "region_key": region_key}
        if use_cache and not declared:
            hit = self.repo.get_resolution(kh)
            if hit:
                return self._notify(self._from_cache(hit), query)
        res = self.compute(dish, portion, place, region_key, declared=declared)
        if persist:
            self.persist(kh, query, res)
        return self._notify(res, query)

    def compute(self, dish: str, portion: str | None = None, place: str | None = None,
                region_key: str | None = None, *, declared: dict | None = None) -> Resolution:
        """The ladder without cache read or write (B6 publish re-runs it for a stored query)."""
        chain: list[dict] = []
        cls = classify(dish)
        if cls.family is None and self.embedder is not None:
            cls = self._semantic_family(dish, cls, chain)
        res = (self._declared(dish, portion, cls, declared, chain)
               or self._product(dish, portion, place, region_key, cls, chain)
               or self._dish(dish, portion, cls, chain, region_key=region_key)
               or self._estimate(dish, portion, cls, chain))
        res.chain = chain
        return res

    def persist(self, kh: str, query: dict, res: Resolution, *, upgrade_task_id=None) -> Resolution:
        row = self.repo.put_resolution(
            key_hash=kh, query=query, provenance=res.nutrition.provenance, nutrition=res.nutrition.model_dump(
                mode="json", include=set(NUTRIENTS) | {"portion"}),
            nutrition_range={k: list(v) for k, v in (res.nutrition.range or {}).items()} or None,
            provenance_chain=res.chain, sources=[s.model_dump(mode="json") for s in res.nutrition.sources],
            confidence=res.nutrition.confidence, status=res.nutrition.status, food_id=res.food_id,
            product_id=res.product_id, recipe_id=res.recipe_id, upgrade_task_id=upgrade_task_id)
        res.resolution_id = row["id"]
        res.nutrition = res.nutrition.model_copy(update={"resolution_id": row["id"]})
        return res

    def _notify(self, res: Resolution, query: dict) -> Resolution:
        """B6: a labelled estimate asks for a background upgrade. Runs in a savepoint so a failure there can
        never fail (or poison the transaction of) the resolve the user is waiting for."""
        if (self.on_provisional is None or res.resolution_id is None or res.nutrition.status != "provisional"
                or res.nutrition.provenance != "estimate"):
            return res
        try:
            with self.c.transaction():
                res.upgrade = self.on_provisional(res, query)
        except Exception:                                  # noqa: BLE001 — upgrade is best effort
            import logging
            logging.getLogger("biteme.research").exception("could not request an upgrade for %r", query.get("dish"))
        return res

    # ---------- rungs ----------
    def _declared(self, dish, portion, cls, declared, chain) -> Resolution | None:
        if not declared or declared.get("kcal") is None:
            chain.append({"rung": "declared", "result": "none"})
            return None
        point = {k: declared.get(k) for k in NUTRIENTS}
        # Menus often print only kcal. Fill macros by scaling the matched reference, labelled in the chain.
        filled = []
        ref = self._dish(dish, None, cls, [], quiet=True)
        if ref and ref.nutrition.kcal:
            f = float(declared["kcal"]) / ref.nutrition.kcal
            for k in NUTRIENTS:
                if point[k] is None and getattr(ref.nutrition, k) is not None:
                    point[k] = round(getattr(ref.nutrition, k) * f, 2)
                    filled.append(k)
        lo, hi = band(point, self.rules["uncertainty"]["declared"])
        src = declared.get("source") or {"title": "Printed on the menu"}
        sources = [SourceRef(**src)] + (ref.nutrition.sources if filled else [])
        chain.append({"rung": "declared", "result": "hit", "scaled_from_reference": filled,
                      "reference_food_id": ref.food_id if (ref and filled) else None})
        return Resolution(Nutrition(**point, range=_rng(lo, hi), provenance="declared", sources=sources,
                                    confidence=0.9 if not filled else 0.8, status="final",
                                    portion=portion or "as served"),
                          "declared", food_id=ref.food_id if ref else None)

    def _product(self, dish, portion, place, region_key, cls, chain) -> Resolution | None:
        rows = self.repo.search_products(norm(dish), region_key, norm(place) or None)
        best = max(rows, key=lambda r: self.rerank(norm(dish), r), default=None)
        score = self.rerank(norm(dish), best) if best else 0
        if not best or score < MATCH_THRESHOLD:
            chain.append({"rung": "product", "result": "none", "best": best and best["name"], "score": round(score, 3)})
            return None
        p = parse_portion(portion, family=cls.family, rules=self.rules, serving_g=best.get("serving_g"),
                          serving_desc=best.get("serving_desc"))
        if p.unit == "serving" and best.get("per_serving"):
            point = {k: (best["per_serving"].get(k) * p.quantity if best["per_serving"].get(k) is not None else None)
                     for k in NUTRIENTS}
        elif best.get("per_100g"):
            point = {k: (best["per_100g"].get(k) * p.grams / 100 if best["per_100g"].get(k) is not None else None)
                     for k in NUTRIENTS}
        else:
            chain.append({"rung": "product", "result": "no_values", "product_id": best["id"]})
            return None
        if point.get("kcal") is None:
            return None
        prov = "usda" if (best.get("source_code_ds") or "").startswith("usda") else "web_published"
        lo, hi = band(point, self.rules["uncertainty"][prov])
        src = [SourceRef(source_id=best["source_id"], title=best.get("source_title") or "Product label",
                         url=best.get("source_url"), attribution=best.get("source_attribution"), publisher=best.get("brand"))]
        chain.append({"rung": "product", "result": "hit", "product_id": best["id"], "score": round(score, 3)})
        return Resolution(Nutrition(**{k: (round(v, 2) if v is not None else None) for k, v in point.items()},
                                    range=_rng(lo, hi), provenance=prov, sources=src,
                                    confidence=round(0.85 * score, 2), status="final", portion=p.label),
                          "product", product_id=best["id"], portion=p, match_score=score)

    def _dish(self, dish, portion, cls, chain, quiet: bool = False, region_key: str | None = None) -> Resolution | None:
        q = norm(dish)
        rows = self.repo.search_foods(q)
        # B8: equal match scores → the user's country dataset first (IN: INDB, US: USDA)
        pref = preferred_datasets(region_key)
        rank = {s: i for i, s in enumerate(pref)}
        scored = sorted(((self.rerank(q, r), r) for r in rows),
                        key=lambda x: (-round(x[0], 3), rank.get(x[1]["source"], len(pref))))
        if not scored or scored[0][0] < MATCH_THRESHOLD:
            if not quiet:
                chain.append({"rung": "dish", "result": "none",
                              "best": scored[0][1]["name"] if scored else None,
                              "score": round(scored[0][0], 3) if scored else 0})
            return None
        score, food = scored[0]
        return self._from_food(food, score, portion, cls, chain, quiet)

    def resolve_food(self, food: dict, portion: str | None = None) -> Resolution | None:
        """B4: nutrition for a KNOWN foods row (the recommendation composer already holds the row), using the
        same published-values → recipe rungs as `_dish`, without a name search. Not cached/persisted."""
        cls = classify(food["name"])
        return self._from_food(food, 1.0, portion, cls, [], True)

    def _from_food(self, food, score, portion, cls, chain, quiet) -> Resolution | None:
        fam = food.get("family") or cls.family
        p = parse_portion(portion, family=fam, rules=self.rules, serving_g=food.get("serving_g"),
                          serving_desc=food.get("serving_desc"))
        prov = "usda" if food["source"] == "usda" else ("indb" if food["source"] == "indb" else food["source"])
        if prov not in ("indb", "usda", "demo", "estimate", "web_published", "derived", "user"):
            prov = "estimate"
        src_row = self.repo.source_by_id(food["source_id"]) if food.get("source_id") else (
            self.repo.dataset_source("indb") if food["source"] == "indb" else
            self.repo.dataset_source("usda_fndds") if food["source"] == "usda" else None)
        sources = _src(src_row, food.get("attribution") or food.get("dataset_source") or "Reference database")
        # 1) published values on the dish row
        point = None
        if p.unit == "serving" and food.get("serving_g") and any(food.get(f"{c}_serving") is not None for c in _V1_COLS.values()):
            point = {k: (v * p.quantity if v is not None else None) for k, v in _food_point(food, "serving").items()}
        elif food.get("kcal_100") is not None:
            point = {k: (v * p.grams / 100 if v is not None else None) for k, v in _food_point(food, "100").items()}
        if point and point.get("kcal") is not None:
            lo, hi = band(point, self.rules["uncertainty"].get(prov, 0.25))
            if not quiet:
                chain.append({"rung": "dish", "result": "hit", "food_id": food["id"], "score": round(score, 3),
                              "values": "published"})
            conf = {"indb": 0.85, "usda": 0.8}.get(prov, 0.5) * min(1.0, score)
            return Resolution(Nutrition(**{k: (round(v, 2) if v is not None else None) for k, v in point.items()},
                                        range=_rng(lo, hi), provenance=prov, sources=sources,
                                        confidence=round(conf * (0.9 if p.assumed else 1.0), 2), status="final",
                                        portion=p.label),
                              prov, food_id=food["id"], portion=p, match_score=score)
        # 2) compute from the active recipe
        recipe = self.repo.active_recipe(food["id"])
        if recipe:
            r = self.compute_recipe(recipe, p)
            if r is not None:
                point, lo, hi, cov, src_codes = r
                if not quiet:
                    chain.append({"rung": "dish", "result": "computed", "food_id": food["id"], "recipe_id": recipe["id"],
                                  "coverage": round(cov, 3), "ingredient_sources": src_codes})
                prov = "indb" if recipe["origin"] == "indb" else ("usda" if recipe["origin"] == "fndds" else "derived")
                ds = [self.repo.dataset_source(c) for c in src_codes]
                if recipe["origin"] == "derived" and recipe.get("source_ids"):
                    # B6: every page the recipe was drafted from + the composition datasets it was computed with
                    sources = [s for sid in recipe["source_ids"] for s in _src(self.repo.source_by_id(sid), "Web reference")]
                srcs = sources + [s for d in ds if d for s in _src(d, d["code"])]
                return Resolution(Nutrition(**point, range=_rng(lo, hi), provenance=prov, sources=srcs,
                                            confidence=round(0.7 * cov * min(1.0, score), 2), status="final",
                                            portion=p.label),
                                  "recipe", food_id=food["id"], recipe_id=recipe["id"], portion=p, match_score=score)
        if not quiet:
            chain.append({"rung": "dish", "result": "matched_without_values", "food_id": food["id"]})
        return None

    def compute_recipe(self, recipe: dict, p: Portion):
        rows = self.repo.recipe_lines_with_nutrients(recipe["id"])
        lines = []
        for r in rows:
            chosen, alts = choose_source(r["sources"])
            lines.append(Line(r["ingredient_id"], r["raw_name"], float(r["grams_raw"]),
                              chosen["per_100g"] if chosen else None, chosen["source_code"] if chosen else None,
                              [a["per_100g"] for a in alts], float(r["mapping_confidence"])))
        c = compute_lines(lines)
        if c.coverage < MIN_RECIPE_COVERAGE or c.totals.get("kcal") is None:
            return None
        yf = family_value(self.rules["yield_factors"], None)
        # Always scale by grams (serving → the reference serving_g or family standard). Recipes store RAW
        # ingredient grams; cooked weight = cooked_weight_g, else raw × yield factor.
        point, lo, hi, _ = per_portion(c, portion_g=p.grams, servings=float(recipe["servings"] or 1),
                                       cooked_weight_g=float(recipe["cooked_weight_g"]) if recipe.get("cooked_weight_g") else None,
                                       yield_factor=yf)
        return point, lo, hi, c.coverage, c.sources

    def _estimate(self, dish, portion, cls, chain) -> Resolution:
        p = parse_portion(portion, family=cls.family, rules=self.rules)
        lo_d, typ, hi_d = family_value(self.rules["density_bounds"], cls.family)
        kcal = typ * p.grams / 100
        pc, cc, fc = family_value(self.rules["macro_priors"], cls.family)
        point = {"kcal": round(kcal, 1), "protein_g": round(kcal * pc / 4, 1), "carbs_g": round(kcal * cc / 4, 1),
                 "fat_g": round(kcal * fc / 9, 1), "fibre_g": None, "sugar_g": None, "sodium_mg": None, "sfa_g": None}
        rng = {"kcal": (round(lo_d * p.grams / 100, 1), round(hi_d * p.grams / 100, 1))}
        chain.append({"rung": "estimate", "result": "hit", "family": cls.family, "rule": "density_bounds+macro_priors",
                      "rules_version": self.rv})
        return Resolution(Nutrition(**point, range=rng, provenance="estimate", sources=[],
                                    confidence=0.3 if cls.family else 0.2, status="provisional", portion=p.label),
                          "estimate", portion=p)

    # ---------- helpers ----------
    def _semantic_family(self, dish, cls, chain):
        try:
            hits = self.repo.search_embeddings("food", self.embedder.embed_query(dish), limit=5)
        except Exception as e:  # noqa: BLE001 — embeddings are an optional hint; never fail a resolve
            chain.append({"rung": "semantic_family", "result": "error", "error": type(e).__name__})
            return cls
        for h in hits:
            if float(h["similarity"]) < 0.80:
                break
            f = self.repo.food(int(h["entity_id"]))
            if f and f.get("family"):
                chain.append({"rung": "semantic_family", "result": "hit", "neighbour_food_id": f["id"],
                              "similarity": round(float(h["similarity"]), 3), "family": f["family"]})
                return type(cls)(f["family"], f.get("role") or cls.role, f.get("cuisine"), None)
        chain.append({"rung": "semantic_family", "result": "none"})
        return cls

    def _from_cache(self, row: dict) -> Resolution:
        n = dict(row["nutrition"])
        rng = {k: tuple(v) for k, v in (row.get("nutrition_range") or {}).items()}
        nut = Nutrition(**{k: n.get(k) for k in NUTRIENTS}, portion=n.get("portion"), range=rng or None,
                        provenance=row["provenance"], sources=[SourceRef(**s) for s in row["sources"]],
                        confidence=float(row["confidence"]), status=row["status"], resolution_id=row["id"])
        return Resolution(nut, "cache", food_id=row["food_id"], product_id=row["product_id"],
                          recipe_id=row["recipe_id"], resolution_id=row["id"], chain=row["provenance_chain"],
                          from_cache=True)

    @staticmethod
    def _rerank(q: str, row: dict) -> float:
        names = [row.get("name_norm") or norm(row.get("name"))] + list(row.get("aliases") or [])
        return max(fuzz.token_sort_ratio(q, n) for n in names if n) / 100.0


def sanity_flags(n: Nutrition, grams: float | None, family: str | None, rules: dict) -> list[str]:
    """Verifier-style checks the resolver attaches to records (B6 reuses them in submit_food_record)."""
    flags = []
    from app.services.nutrition.compute import kcal_density_ok
    ok = kcal_density_ok(n.kcal, grams, family_value(rules["density_bounds"], family))
    if ok is False:
        flags.append("kcal_density_out_of_bounds")
    a = atwater_kcal(n.protein_g, n.carbs_g, n.fat_g)
    if a and n.kcal and abs(a - n.kcal) / n.kcal > 0.25:
        flags.append("atwater_mismatch")
    return flags
