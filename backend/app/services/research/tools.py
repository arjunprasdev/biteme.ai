"""The five function tools of the Nutrition research agent, executed IN OUR WORKER (B0/B1: Sarvam never calls
our API; a streamed turn pauses with a function-call request, we run the calls here and submit the results).

    lookup_indb        INDB dishes + INDB/IFCT ingredients
    lookup_usda        USDA FNDDS dishes + USDA ingredients
    map_ingredients    names → ≤ 5 ingredient candidates each (only ids with composition rows are usable)
    compute_nutrition  deterministic totals for mapped lines (compute.compute_lines) — a completeness check
    submit_food_record verifier + persist (records.py); rejected records are logged with reasons

Every call is checked by guard.identifier_problems first; a call with identifier-like arguments is refused and
not executed. Tool outputs never contain user data (the job has only dish, portion, region_key).
`dry_run=True` (evals): nothing is written; the verdict carries the code-computed values.
`exclude_food_ids` (evals): hides held-out dishes so the agent cannot look up the answer.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import fuzz

from app.db.repos.food_graph import FoodGraphRepo
from app.services.nutrition.resolver import MATCH_THRESHOLD, NutritionResolver
from app.services.nutrition.rules import NUTRIENTS, load_rules
from app.services.nutrition.text import norm
from app.services.research import records
from app.services.research.guard import identifier_problems

log = logging.getLogger("biteme.research")
MAX_SUBMITS = 3
INDB_CODES = ("indb", "ifct", "indb_us_fct", "indb_uk_fct")
USDA_CODES = ("usda_foundation", "usda_sr_legacy", "usda_fndds", "usda_branded")


@dataclass
class ResearchTools:
    conn: Any
    job: dict                                       # {dish, portion, region_key}
    task_id: Any = None
    fetcher: Any = None
    agent_version: str | None = None
    dry_run: bool = False
    exclude_food_ids: frozenset[int] = frozenset()
    rules: dict = field(default_factory=dict)
    trace: list[dict] = field(default_factory=list)
    submissions: list[dict] = field(default_factory=list)
    accepted: records.Verdict | None = None

    def __post_init__(self):
        self.repo = FoodGraphRepo(self.conn)
        self.rules = self.rules or load_rules(self.conn)

    # ---------------------------------------------------------------- dispatch
    def call(self, name: str, arguments: Any, call_id: str | None = None) -> dict:
        """One function call → {"toolCallId", "output": json string}. Never raises."""
        t0 = time.perf_counter()
        try:
            args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
        except (ValueError, TypeError):
            out, ok = {"error": "arguments must be a JSON object"}, False
        else:
            bad = identifier_problems(args)
            if bad:
                out, ok = {"error": "refused: arguments look like user identifiers", "fields": bad}, False
                log.warning("research tool %s refused identifier-like args at %s", name, bad)
            elif name not in TOOLS:
                out, ok = {"error": f"unknown tool {name}"}, False
            else:
                try:
                    out, ok = TOOLS[name](self, args), True
                except Exception as e:              # noqa: BLE001 — the agent gets an error, the task continues
                    log.exception("research tool %s failed", name)
                    out, ok = {"error": f"{type(e).__name__}"}, False
        self.trace.append({"tool": name, "ok": ok and "error" not in out,
                           "ms": round((time.perf_counter() - t0) * 1000, 1)})
        return {"toolCallId": call_id, "output": json.dumps(out, default=str)}

    # ---------------------------------------------------------------- lookups
    def _dishes(self, name: str, sources: tuple[str, ...]) -> list[dict]:
        q = norm(name)
        rows = [r for r in self.repo.search_foods(q, limit=20)
                if r["source"] in sources and r["id"] not in self.exclude_food_ids]
        scored = sorted(((NutritionResolver._rerank(q, r), r) for r in rows), key=lambda x: -x[0])[:5]
        return [{"food_id": r["id"], "name": r["name"], "score": round(s, 3), "family": r.get("family"),
                 "confident": s >= MATCH_THRESHOLD} for s, r in scored]

    def _ingredients(self, name: str, codes: tuple[str, ...]) -> list[dict]:
        q = norm(name)
        out = []
        for r in self.repo.search_ingredients(q, limit=15):
            have = [c for c in r["source_codes"] if c in codes]
            if have:
                out.append({"ingredient_id": r["id"], "name": r["canonical_name"], "sources": have,
                            "score": round(max(fuzz.token_set_ratio(q, n) for n in [r["name_norm"], *r["aliases"]]) / 100, 3)})
        return sorted(out, key=lambda x: -x["score"])[:5]

    def lookup_indb(self, a: dict) -> dict:
        d = self._dishes(a["name"], ("indb",))
        return {"dishes": d, "ingredients": self._ingredients(a["name"], INDB_CODES),
                "confident_match": any(x["confident"] for x in d)}

    def lookup_usda(self, a: dict) -> dict:
        d = self._dishes(a["name"], ("usda",))
        return {"dishes": d, "ingredients": self._ingredients(a["name"], USDA_CODES),
                "confident_match": any(x["confident"] for x in d)}

    # ---------------------------------------------------------------- mapping + compute
    def map_ingredients(self, a: dict) -> dict:
        mapped, unmapped = {}, []
        for name in (a.get("names") or [])[:40]:
            q = norm(str(name))
            cands = []
            for r in self.repo.search_ingredients(q, limit=12):
                score = max(fuzz.token_set_ratio(q, n) for n in [r["name_norm"], *(r["aliases"] or [])] if n) / 100
                if score >= 0.6:
                    cands.append({"ingredient_id": r["id"], "name": r["canonical_name"], "score": round(score, 3),
                                  "has_composition": bool(r["source_codes"]), "sources": list(r["source_codes"])})
            cands = sorted(cands, key=lambda c: (-c["has_composition"], -c["score"]))[:5]
            if cands:
                mapped[str(name)] = cands
            else:
                unmapped.append(str(name))
        return {"mapped": mapped, "unmapped": unmapped,
                "note": "Use only ingredient_id values listed here; prefer has_composition=true."}

    def compute_nutrition(self, a: dict) -> dict:
        reasons: list[str] = []
        lines = records._valid_lines(self.conn, a.get("lines") or [], reasons, "lines")
        if not lines:
            return {"error": "no valid lines", "reasons": reasons}
        c = records.compute_draft(self.conn, lines)
        return {"per_serving": {k: c.totals.get(k) for k in NUTRIENTS}, "range_kcal": [c.lo.get("kcal"), c.hi.get("kcal")],
                "coverage": round(c.coverage, 3), "unmapped": c.unmapped, "line_issues": reasons,
                "note": "Computed by BiteMe from composition tables. Do not restate these numbers."}

    # ---------------------------------------------------------------- submit
    def submit_food_record(self, a: dict) -> dict:
        dish, region = self.job["dish"], self.job.get("region_key")
        kind = a.get("kind")
        if len(self.submissions) >= MAX_SUBMITS:
            return {"accepted": False, "reasons": ["too_many_submissions"]}
        if kind == "none_needed":
            r = NutritionResolver(self.conn, rules=self.rules).resolve(dish, self.job.get("portion"), None, region,
                                                                       use_cache=False, persist=False)
            ok = r.rung != "estimate" and (r.food_id not in self.exclude_food_ids)
            v = records.Verdict(ok, "none_needed", [] if ok else ["no_confident_match_in_indb_or_usda"])
            self.submissions.append({"kind": kind, "accepted": ok, "reasons": v.reasons})
            if ok:
                self.accepted = v
            return v.public()
        if kind == "derived":
            v, srcs = records.verify_derived(self.conn, dish, region, a.get("drafts") or [], a.get("sources"), self.rules)
            if v.accepted and not self.dry_run:
                records.persist_derived(self.conn, dish, v, srcs, self.task_id)
        elif kind == "web_published":
            v, srcs = records.verify_panel(self.conn, dish, region, a.get("panel") or {}, self.fetcher, self.rules)
            if v.accepted and not self.dry_run:
                records.persist_panel(self.conn, dish, v, srcs)
        else:
            return {"accepted": False, "reasons": [f"unknown_kind:{kind}"]}
        if not self.dry_run:
            records.log_submission(self.conn, task_id=self.task_id, dish=dish, region_key=region, v=v,
                                   agent_version=self.agent_version)
        if not v.accepted:
            log.info("research record rejected for %r: %s", dish, v.reasons)
        self.submissions.append({"kind": v.kind, "accepted": v.accepted, "reasons": v.reasons, "notes": v.notes})
        if v.accepted:
            self.accepted = v
        return v.public()


TOOLS = {"lookup_indb": ResearchTools.lookup_indb, "lookup_usda": ResearchTools.lookup_usda,
         "map_ingredients": ResearchTools.map_ingredients, "compute_nutrition": ResearchTools.compute_nutrition,
         "submit_food_record": ResearchTools.submit_food_record}
