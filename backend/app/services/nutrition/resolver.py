"""Nutrition Resolver (ARCHITECTURE-v3.1 §3.4): dish + portion (+ place, region) -> NutritionFacts with sources.

Ladder (first rung that applies wins; no model is involved):
  1. cache        nutrition_resolutions by resolution_key(...)
  2. declared     menu-printed kcal (macros scaled from the best dish match, else the class prior)
  3. indb         INDB recipe (foods.source='indb'), published per-100 g / per-serving values
  4. usda         USDA FNDDS dish (foods.source='usda'), then a USDA Branded product
  5. (B6)         web_published / derived from the Nutrition agent
  6. estimate     dish-class prior derived from INDB + FNDDS medians; labelled, status provisional

Results are written to nutrition_resolutions (provisional for estimates); upgrade_task_id stays None until B6."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from rapidfuzz import fuzz

from app.db.repos.food_graph import resolution_key
from app.domain.models import NUTRIENTS, NutritionFacts, Provenance, SourceRef
from app.services.nutrition.classify import classify
from app.services.nutrition.compute import BASE_UNCERTAINTY, facts, food_values, per_100g_values, scaled
from app.services.nutrition.rules import NutritionRules
from app.services.nutrition.text import normalise

MATCH_THRESHOLD = 0.84            # same bar as the v1 matcher (app.services.nutrition.matcher)
INDB_URL = "https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-"
FDC_FOOD_URL = "https://fdc.nal.usda.gov/food-details/{code}/nutrients"
_NUM = re.compile(r"^\s*(\d+(?:\.\d+)?|\d+\s*/\s*\d+)\s*(.*)$")


# ---------- portions ----------
@dataclass(frozen=True)
class PortionSpec:
    text: str                  # normalised, part of the cache key ("standard", "2 idli", "250 g")
    count: float = 1.0
    unit: str | None = None


def parse_portion(portion: str | None, rules: NutritionRules) -> PortionSpec:
    t = re.sub(r"\s+", " ", (portion or "").strip().lower())
    if t in ("", "standard", "serving", "1 serving", "a serving", "one serving", "regular", "default"):
        return PortionSpec("standard")
    count, rest = 1.0, t
    m = _NUM.match(t)
    if m:
        raw = m.group(1).replace(" ", "")
        a, _, b = raw.partition("/")
        count = float(a) / float(b) if b else float(a)
        rest = m.group(2)
    else:
        first, _, tail = t.partition(" ")
        word = rules.word_number(first)
        if word is not None:
            count, rest = word, tail
    rest = re.sub(r"^(of |x )", "", rest.strip())
    unit = rest.split(" ")[0] if rest else None
    return PortionSpec(f"{count:g} {rest}".strip(), count, unit)


def portion_grams(spec: PortionSpec, *, name_norm: str, family: str, rules: NutritionRules,
                  food: dict | None = None) -> tuple[float | None, float, str]:
    """(grams or None, servings multiplier, description). None grams = use the reference serving × multiplier."""
    if spec.text == "standard":
        if food is not None:
            return None, 1.0, food.get("serving_desc") or "1 serving"
        return rules.serving_grams(family), 1.0, f"1 serving (~{rules.serving_grams(family):g} g)"
    unit = spec.unit or ""
    per_unit = rules.unit_grams(unit) if unit else None
    if per_unit is not None:
        return spec.count * per_unit, 1.0, spec.text
    if not unit or rules.is_piece_unit(unit) or unit in name_norm.split():
        piece = rules.piece_grams(name_norm)
        if piece is not None:
            return spec.count * piece, 1.0, spec.text
    if food is not None:
        return None, spec.count, f"{spec.count:g} × {food.get('serving_desc') or 'serving'}"
    return spec.count * rules.serving_grams(family), 1.0, spec.text


# ---------- matching ----------
@dataclass
class Match:
    row: dict
    score: float
    kind: str                  # 'food' | 'product'


def match_score(q: str, row: dict) -> float:
    labels = [row.get("name_norm") or "", *(row.get("aliases") or [])]
    return max((fuzz.token_sort_ratio(q, label) / 100 for label in labels if label), default=0.0)


def best_of(q: str, rows: list[dict], kind: str) -> Match | None:
    """Highest score; ties prefer the generic item ("…, NFS") and the shorter name."""
    scored = [(match_score(q, r), r) for r in rows]
    scored.sort(key=lambda sr: (-sr[0], "nfs" not in (sr[1].get("name_norm") or ""), len(sr[1].get("name") or "")))
    if scored and scored[0][0] >= MATCH_THRESHOLD:
        return Match(scored[0][1], round(scored[0][0], 3), kind)
    return None


# ---------- result ----------
@dataclass
class Resolution:
    dish: str
    portion: str
    portion_g: float | None
    nutrition: NutritionFacts
    match: dict | None = None
    provenance_chain: list[dict] = field(default_factory=list)
    key_hash: str = ""
    resolution_id: int | None = None
    cached: bool = False
    upgrade_task_id: str | None = None

    @property
    def provenance(self) -> Provenance:
        return self.nutrition.provenance

    def to_dict(self) -> dict:
        out = asdict(self)
        out["nutrition"] = self.nutrition.model_dump(mode="json")
        return out


class NutritionResolver:
    def __init__(self, repos: Any, rules: NutritionRules):
        self.repos = repos
        self.rules = rules
        self._sources: dict[str, dict | None] = {}

    async def resolve(self, dish: str, portion: str | None = None, *, place: str | None = None,
                      region_key: str | None = None, declared: dict | None = None,
                      use_cache: bool = True) -> Resolution | None:
        """None only when nothing at all is known (no match and no class priors seeded yet)."""
        q = normalise(dish)
        if not q:
            return None
        spec = parse_portion(portion, self.rules)
        place_key = (place or "") + (f"|declared:{float(declared['kcal']):g}" if declared else "")
        key = resolution_key(q, spec.text, place=place_key, region_key=region_key, rules_version=self.rules.version)
        if use_cache:
            row = await self.repos.food_graph.get_resolution(key)
            if row is not None:
                return self._from_row(row)
        family = classify(dish).family
        best = await self._match(q)
        if declared and declared.get("kcal"):
            result = await self._declared(dish, q, spec, family, best, float(declared["kcal"]), place)
        elif best is not None:
            result = await self._matched(dish, q, spec, family, best)
        else:
            result = self._estimate(dish, q, spec, family)
            if result is None:
                return None
        result.key_hash = key
        return await self._store(result, place=place, region_key=region_key)

    # ----- rungs -----
    async def _match(self, q: str) -> Match | None:
        for sources in (["indb"], ["usda"]):
            m = best_of(q, await self.repos.foods.search_sources(q, sources, limit=12), "food")
            if m is not None:
                return m
        products = await self.repos.food_graph.search_products(q, limit=8)
        return best_of(q, products, "product")

    async def _matched(self, dish: str, q: str, spec: PortionSpec, family: str, m: Match) -> Resolution:
        row = m.row
        if m.kind == "product":
            grams, mult, desc = portion_grams(spec, name_norm=q, family=family, rules=self.rules,
                                              food={"serving_desc": row.get("serving_desc")})
            per_serving, per_100g = row.get("per_serving") or {}, row.get("per_100g") or {}
            if grams is not None and per_100g:
                values = per_100g_values(per_100g, grams)
            elif per_serving:
                values = scaled({k: float(per_serving.get(k) or 0) for k in NUTRIENTS}, mult)
                grams = float(row["serving_g"]) * mult if row.get("serving_g") else None
            else:
                values = per_100g_values(per_100g, float(row.get("serving_g") or 100) * mult)
            provenance: Provenance = "usda"
            sources = [await self._dataset_ref("usda_branded", row.get("source_id"),
                                               url=FDC_FOOD_URL.format(code=row["source_code"]) if row.get("source_code") else None)]
            match = {"kind": "product", "product_id": row["id"], "name": row["name"], "brand": row.get("brand"),
                     "score": m.score}
        else:
            grams, mult, desc = portion_grams(spec, name_norm=q, family=row.get("family") or family, rules=self.rules,
                                              food=row)
            values = food_values(row, grams) if grams is not None else scaled(food_values(row), mult)
            if grams is None and row.get("serving_g"):
                grams = float(row["serving_g"]) * mult
            provenance = "indb" if row["source"] == "indb" else "usda"
            sources = await self._food_sources(row)
            match = {"kind": "food", "food_id": row["id"], "name": row["name"], "source": row["source"],
                     "score": m.score}
        chain = [{"rung": provenance, **match}]
        u = BASE_UNCERTAINTY[provenance] + (1 - m.score) / 2
        out = facts(values, provenance=provenance, sources=sources, uncertainty=u)
        out = self._sanity(out, values, grams, row.get("family") or family, chain)
        return Resolution(dish, desc, grams, out, match, chain)

    async def _declared(self, dish: str, q: str, spec: PortionSpec, family: str, best: Match | None,
                        kcal: float, place: str | None) -> Resolution:
        if best is not None:
            base = await self._matched(dish, q, spec, family, best)
            base_values = {k: getattr(base.nutrition, k) for k in NUTRIENTS}
            macro_source = base.match
            grams = base.portion_g
        else:
            est = self._estimate(dish, q, spec, family)
            base_values = {k: getattr(est.nutrition, k) for k in NUTRIENTS} if est else {k: 0.0 for k in NUTRIENTS}
            macro_source = {"kind": "class_prior", "family": family} if est else None
            grams = est.portion_g if est else None
        ratio = kcal / base_values["kcal"] if base_values.get("kcal") else 0.0
        values = {k: (kcal if k == "kcal" else v * ratio) for k, v in base_values.items()}
        sources = [SourceRef(kind="menu", title=f"Menu-declared calories{f' ({place})' if place else ''}")]
        if best is not None:
            sources += base.nutrition.sources
        out = facts(values, provenance="declared", sources=sources,
                    uncertainty=BASE_UNCERTAINTY["declared"] if best else self.rules.estimate_uncertainty)
        rng = dict(out.range or {})
        rng["kcal"] = (round(kcal, 1), round(kcal, 1))
        out = out.model_copy(update={"range": rng})
        chain = [{"rung": "declared", "kcal": kcal}, {"rung": "macros", **(macro_source or {"kind": "none"})}]
        return Resolution(dish, spec.text if spec.text != "standard" else "as served", grams, out, macro_source, chain)

    def _estimate(self, dish: str, q: str, spec: PortionSpec, family: str) -> Resolution | None:
        prior = self.rules.class_prior(family)
        if prior is None:
            return None
        grams, _, desc = portion_grams(spec, name_norm=q, family=family, rules=self.rules)
        values = per_100g_values(prior["per_100g"], grams)
        title = (f"BiteMe dish-class prior: {prior['family']} (median of {prior.get('n', 0)} INDB/FNDDS dishes, "
                 f"rules v{self.rules.version})")
        out = facts(values, provenance="estimate", sources=[SourceRef(kind="dataset", title=title)],
                    uncertainty=self.rules.estimate_uncertainty, status="provisional")
        chain = [{"rung": "estimate", "family": prior["family"], "n": prior.get("n")}]
        return Resolution(dish, desc, grams, out, None, chain)

    # ----- helpers -----
    def _sanity(self, out: NutritionFacts, values: dict, grams: float | None, family: str,
                chain: list[dict]) -> NutritionFacts:
        """Flag (never alter) values outside the family's kcal/100 g density bounds."""
        if not grams:
            return out
        density = values["kcal"] / grams * 100
        lo, hi = self.rules.density_bounds(family)
        if lo <= density <= hi:
            return out
        chain.append({"rung": "check", "warning": "density_out_of_bounds", "kcal_per_100g": round(density, 1),
                      "bounds": [lo, hi], "family": family})
        return out.model_copy(update={"confidence": round(max(0.2, out.confidence - 0.2), 2)})

    async def _source(self, code: str) -> dict | None:
        if code not in self._sources:
            self._sources[code] = await self.repos.food_graph.source_by_code(code)
        return self._sources[code]

    async def _dataset_ref(self, code: str, source_id: int | None = None, *, url: str | None = None,
                           attribution: str | None = None) -> SourceRef:
        src = await self._source(code) or {}
        return SourceRef(source_id=source_id or src.get("id"), kind="dataset", title=src.get("title") or code,
                         url=url or src.get("url"), attribution=attribution or src.get("attribution"))

    async def _food_sources(self, food: dict) -> list[SourceRef]:
        if food["source"] == "indb":
            refs = [await self._dataset_ref("indb", food.get("source_id"), url=INDB_URL,
                                            attribution=food.get("attribution"))]
            if food.get("source_url"):
                refs.append(SourceRef(kind="web_page", title="Recipe source (INDB open-source recipe)",
                                      url=food["source_url"]))
            return refs
        return [await self._dataset_ref("usda_fndds", food.get("source_id"),
                                        url=FDC_FOOD_URL.format(code=food.get("source_code")),
                                        attribution=food.get("attribution"))]

    async def _store(self, r: Resolution, *, place: str | None, region_key: str | None) -> Resolution:
        n = r.nutrition
        expires = (datetime.now(timezone.utc) + timedelta(days=self.rules.estimate_ttl_days)
                   if n.provenance == "estimate" else None)
        query = {"dish": r.dish, "portion": r.portion, "portion_g": r.portion_g, "place": place,
                 "region_key": region_key, "match": r.match}
        row = await self.repos.food_graph.put_resolution(
            r.key_hash, query, provenance=n.provenance, nutrition={k: getattr(n, k) for k in NUTRIENTS},
            confidence=n.confidence, status=n.status,
            nutrition_range={k: list(v) for k, v in (n.range or {}).items()} or None,
            provenance_chain=r.provenance_chain, sources=[s.model_dump(mode="json") for s in n.sources],
            food_id=(r.match or {}).get("food_id"), product_id=(r.match or {}).get("product_id"), expires_at=expires)
        if row is None:  # a final value already exists for this key: never downgrade it
            row = await self.repos.food_graph.get_resolution(r.key_hash)
            return self._from_row(row) if row else r
        r.resolution_id = row["id"]
        return r

    @staticmethod
    def _from_row(row: dict) -> Resolution:
        q = row.get("query") or {}
        rng = {k: tuple(v) for k, v in (row.get("nutrition_range") or {}).items()} or None
        n = NutritionFacts(**{k: float((row.get("nutrition") or {}).get(k) or 0) for k in NUTRIENTS}, range=rng,
                           provenance=row["provenance"], sources=[SourceRef(**s) for s in row.get("sources") or []],
                           confidence=float(row["confidence"]), status=row["status"])
        return Resolution(q.get("dish", ""), q.get("portion", ""), q.get("portion_g"), n, q.get("match"),
                          list(row.get("provenance_chain") or []), row["key_hash"], row["id"], cached=True,
                          upgrade_task_id=row.get("upgrade_task_id"))
