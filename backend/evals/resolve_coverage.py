"""B2 acceptance: share of the dish list that resolves without 'estimate'; every result must have sources
(except estimate). Records the run in eval_runs (suite='resolve_coverage').
  python -m evals.resolve_coverage --dsn $DB [--list evals/dishes_200.txt] [--target 0.90] [--report out.csv]"""
from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.nutrition.resolver import NutritionResolver  # noqa: E402


def run(conn, dishes: list[str], target: float = 0.90, record: bool = True, report: Path | None = None) -> dict:
    r = NutritionResolver(conn)
    rows, rungs = [], Counter()
    for d in dishes:
        res = r.resolve(d, persist=False, use_cache=False)
        n = res.nutrition
        rungs[res.rung] += 1
        rows.append({"dish": d, "rung": res.rung, "provenance": n.provenance, "kcal": n.kcal,
                     "portion": n.portion, "confidence": n.confidence, "sources": len(n.sources),
                     "food_id": res.food_id, "match": res.match_score})
    total = len(rows)
    non_est = sum(1 for x in rows if x["provenance"] != "estimate")
    unsourced = [x["dish"] for x in rows if x["provenance"] != "estimate" and x["sources"] == 0]
    metrics = {"total": total, "resolved_without_estimate": non_est,
               "share": round(non_est / total, 4) if total else 0, "by_rung": dict(rungs),
               "unsourced_non_estimates": unsourced}
    passed = metrics["share"] >= target and not unsourced
    if report:
        with report.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader(); w.writerows(rows)
    if record:
        conn.execute("insert into public.eval_runs (suite, metrics, passed, notes) values ('resolve_coverage', %s, %s, %s)",
                     (Jsonb(metrics), passed, f"target {target}"))
    return {**metrics, "passed": passed}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    ap.add_argument("--list", type=Path, default=Path(__file__).with_name("dishes_200.txt"))
    ap.add_argument("--target", type=float, default=0.90)
    ap.add_argument("--report", type=Path)
    a = ap.parse_args()
    dishes = [l.strip() for l in a.list.read_text().splitlines() if l.strip() and not l.startswith("#")]
    with psycopg.connect(a.dsn, row_factory=dict_row) as c:
        out = run(c, dishes, a.target, report=a.report)
        c.commit()
    print(out)
    sys.exit(0 if out["passed"] else 1)
