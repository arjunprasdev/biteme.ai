"""Accuracy harness (B2): rebuild held-out dishes from their ingredient lines and compare with the
published values. Deterministic hold-out: 100 INDB + 50 FNDDS dishes (hash of food id), rest = calibration.

Why two metrics
  * Composition error (yield-independent): protein/fat/carb share of energy, computed vs published.
    Tests ingredient mapping + composition data without needing cooked weights.
  * kcal per 100 g MAPE after yield calibration: implied yield = (computed total kcal / published kcal per
    100 g × 100) / raw grams. Median implied yield per family is fitted on the calibration split and applied
    to the hold-out (no leakage). The fitted medians are printed — candidates for yield_factors v2.
Records into eval_runs (suite='nutrition_accuracy').
  python -m evals.nutrition_accuracy --dsn $DB [--indb 100] [--fndds 50]"""
from __future__ import annotations

import argparse
import hashlib
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db.repos.food_graph import FoodGraphRepo  # noqa: E402
from app.services.nutrition.compute import Line, choose_source, compute_lines  # noqa: E402

MIN_COVERAGE = 0.85


def _h(i: int) -> int:
    return int(hashlib.sha256(str(i).encode()).hexdigest()[:8], 16)


def _shares(p, c, f):
    e = 4 * (p or 0) + 4 * (c or 0) + 9 * (f or 0)
    return None if not e else (4 * (p or 0) / e, 4 * (c or 0) / e, 9 * (f or 0) / e)


def candidates(conn, origin: str) -> list[dict]:
    return conn.execute(
        """select f.id, f.name, f.family, f.kcal_100, f.protein_100, f.carbs_100, f.fat_100, r.id as recipe_id
             from public.foods f join public.recipes r on r.food_id = f.id and r.status = 'active' and r.origin = %s
            where f.kcal_100 is not null and f.kcal_100 > 0 order by f.id""", (origin,)).fetchall()


def rebuild(repo: FoodGraphRepo, recipe_id: int):
    lines = []
    for r in repo.recipe_lines_with_nutrients(recipe_id):
        chosen, alts = choose_source(r["sources"])
        lines.append(Line(r["ingredient_id"], r["raw_name"], float(r["grams_raw"]),
                          chosen["per_100g"] if chosen else None, chosen["source_code"] if chosen else None,
                          [a["per_100g"] for a in alts], float(r["mapping_confidence"])))
    return compute_lines(lines)


def evaluate(conn, n_indb: int = 100, n_fndds: int = 50, record: bool = True) -> dict:
    repo = FoodGraphRepo(conn)
    out = {}
    for origin, n_hold in (("indb", n_indb), ("fndds", n_fndds)):
        rows = []
        for f in candidates(conn, origin):
            c = rebuild(repo, f["recipe_id"])
            if c.coverage < MIN_COVERAGE or not c.totals.get("kcal"):
                continue
            implied = (c.totals["kcal"] / float(f["kcal_100"]) * 100) / c.raw_weight_g if c.raw_weight_g else None
            rows.append({**f, "c": c, "implied_yield": implied})
        rows.sort(key=lambda r: _h(r["id"]))
        hold, calib = rows[:n_hold], rows[n_hold:]
        fam_yield = defaultdict(list)
        for r in calib:
            if r["implied_yield"]:
                fam_yield[r["family"] or "_default"].append(r["implied_yield"])
        med = {k: statistics.median(v) for k, v in fam_yield.items() if len(v) >= 3}
        all_med = statistics.median([y for v in fam_yield.values() for y in v]) if fam_yield else 1.0
        ape, comp_err = [], []
        for r in hold:
            y = med.get(r["family"] or "_default", all_med)
            pred_100 = r["c"].totals["kcal"] / (r["c"].raw_weight_g * y) * 100
            ape.append(abs(pred_100 - float(r["kcal_100"])) / float(r["kcal_100"]))
            a = _shares(r["c"].totals.get("protein_g"), r["c"].totals.get("carbs_g"), r["c"].totals.get("fat_g"))
            b = _shares(*(float(r[k]) if r[k] is not None else None for k in ("protein_100", "carbs_100", "fat_100")))
            if a and b:
                comp_err.append(sum(abs(x - z) for x, z in zip(a, b)) / 3)
        out[origin] = {"eligible": len(rows), "holdout": len(hold),
                       "kcal100_mape": round(statistics.mean(ape), 4) if ape else None,
                       "kcal100_median_ape": round(statistics.median(ape), 4) if ape else None,
                       "macro_share_mae": round(statistics.mean(comp_err), 4) if comp_err else None,
                       "fitted_yield_by_family": {k: round(v, 3) for k, v in sorted(med.items())}}
    if record:
        conn.execute("insert into public.eval_runs (suite, metrics, passed, notes) values ('nutrition_accuracy', %s, %s, %s)",
                     (Jsonb(out), True, "B2 baseline (no pass/fail gate yet; gate set in B6)"))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    ap.add_argument("--indb", type=int, default=100)
    ap.add_argument("--fndds", type=int, default=50)
    a = ap.parse_args()
    with psycopg.connect(a.dsn, row_factory=dict_row) as c:
        print(evaluate(c, a.indb, a.fndds))
        c.commit()
