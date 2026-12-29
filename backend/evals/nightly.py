"""Nightly evaluation job + gate (B9). Runs every suite, records EVERY suite in eval_runs (ran, failed or
skipped-with-reason), then one summary row (suite='nightly').

    python -m evals.nightly --dsn $BITEME_EVAL_DSN [--suites reco_rules,voice,...] [--gate reco_rules,voice]

Suites (eval_runs.suite)
  reco_rules                golden recommendation rules, 60 cases (rolled-back txn; synthetic demo catalog)
  voice                     voice golden set, 40 utterances via the real WS gateway (offline fakes unless --live)
  nutrition_accuracy        rebuild held-out INDB/FNDDS dishes vs published values — needs the B2 data run
  resolve_coverage          share of evals/dishes_200.txt resolved without 'estimate' — needs the B2 data run
  nutrition_accuracy_agent  hosted research agent on held-out dishes — needs BITEME_EVAL_AGENT_ID (+ version) and
                            SARVAM_API_KEY; otherwise recorded as skipped
A suite whose prerequisite is missing is recorded with passed=false, metrics.status='skipped' and the reason —
never silently omitted. Exit code: 0 when every GATE suite (default BITEME_EVAL_GATE='reco_rules,voice') ran and
passed, else 1 (use it as the CI/deploy gate).

Where: a staging/eval database, never production — the voice suite commits a test user and (temporarily) the
demo catalog. The job refuses a DSN equal to DATABASE_URL when BITEME_ENV=production.
Schedule: cron / GitHub Actions (see ops/nightly-evals.yml), e.g. 22:00 UTC (03:30 IST), after the 21:00 UTC
research run.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ALL = ("reco_rules", "voice", "nutrition_accuracy", "resolve_coverage", "nutrition_accuracy_agent")
VERSION = "b9.1"


def _record(dsn: str, suite: str, metrics: dict, passed: bool, notes: str, **cols) -> None:
    with psycopg.connect(dsn) as c:
        c.execute("""insert into public.eval_runs (suite, model, prompt_version, agent_version, metrics, passed, notes)
                     values (%s, %s, %s, %s, %s, %s, %s)""",
                  (suite, cols.get("model"), cols.get("prompt_version"), cols.get("agent_version"), Jsonb(metrics),
                   passed, notes))


def _has_dataset(dsn: str) -> tuple[bool, str]:
    with psycopg.connect(dsn) as c:
        n = c.execute("""select count(*) from public.foods f join public.recipes r on r.food_id = f.id
                          where r.origin = 'indb' and r.status = 'active'""").fetchone()[0]
    return (n > 0, f"{n} active INDB recipes")


# ---------------------------------------------------------------- suite runners: -> (status, passed, metrics, note)
def s_reco_rules(dsn: str, a) -> tuple[str, bool, dict, str]:
    from evals.reco_rules import run
    r = run(dsn, record=True)
    return "ran", r["passed"] is True, {"n": r["n"], "passed_cases": r["passed_cases"],
                                        "latency_ms_p95": r.get("latency_ms_p95")}, ""


def s_voice(dsn: str, a) -> tuple[str, bool, dict, str]:
    from evals.voice import run
    r = run(dsn, live=a.live, record=True)
    return "ran", r["passed"] is True, {k: r.get(k) for k in ("n", "passed_cases", "intent_acc", "language_acc",
                                                              "localized_rate", "mode")}, ""


def s_nutrition_accuracy(dsn: str, a) -> tuple[str, bool, dict, str]:
    ok, why = _has_dataset(dsn)
    if not ok:
        return "skipped", False, {}, f"no INDB recipe data loaded ({why}); run the B2 data jobs on this database"
    from evals.nutrition_accuracy import evaluate
    with psycopg.connect(dsn, row_factory=dict_row) as c:
        out = evaluate(c, record=True)
        c.commit()
    return "ran", True, {k: {kk: v.get(kk) for kk in ("holdout", "kcal100_mape", "macro_share_mae")}
                         for k, v in out.items()}, "baseline metric (no gate threshold defined)"


def s_resolve_coverage(dsn: str, a) -> tuple[str, bool, dict, str]:
    ok, why = _has_dataset(dsn)
    if not ok:
        return "skipped", False, {}, f"no INDB data loaded ({why}); coverage would only measure the empty graph"
    from evals.resolve_coverage import run
    lst = Path(__file__).with_name("dishes_200.txt")
    dishes = [l.strip() for l in lst.read_text().splitlines() if l.strip() and not l.startswith("#")]
    with psycopg.connect(dsn, row_factory=dict_row) as c:
        out = run(c, dishes, record=True)
        c.commit()
    return "ran", bool(out["passed"]), {"share": out["share"], "total": out["total"]}, ""


def s_nutrition_accuracy_agent(dsn: str, a) -> tuple[str, bool, dict, str]:
    agent_id, ver = os.environ.get("BITEME_EVAL_AGENT_ID"), os.environ.get("BITEME_EVAL_AGENT_VERSION")
    if not (agent_id and ver and os.environ.get("SARVAM_API_KEY")):
        return "skipped", False, {}, "BITEME_EVAL_AGENT_ID / BITEME_EVAL_AGENT_VERSION / SARVAM_API_KEY not set"
    ok, why = _has_dataset(dsn)
    if not ok:
        return "skipped", False, {}, f"no INDB data loaded ({why})"
    from app.providers.sarvam_managed_agents import ManagedAgentsClient
    from app.services.research.guard import PrivacyGuardedAgent
    from evals.nutrition_accuracy import evaluate_agent
    with psycopg.connect(dsn, row_factory=dict_row) as c:
        out = evaluate_agent(c, PrivacyGuardedAgent(ManagedAgentsClient(agent_id, agent_version=ver)),
                             agent_version=ver, record=True)
        c.commit()
    return "ran", bool(out.get("passed")), {k: v for k, v in out.items() if k != "per_dish"}, ""


RUNNERS = {"reco_rules": s_reco_rules, "voice": s_voice, "nutrition_accuracy": s_nutrition_accuracy,
           "resolve_coverage": s_resolve_coverage, "nutrition_accuracy_agent": s_nutrition_accuracy_agent}


def run(dsn: str, suites: list[str], gate: list[str], *, live: bool = False) -> dict:
    class A:
        pass
    a = A()
    a.live = live
    t_all = time.perf_counter()
    results: dict[str, dict] = {}
    for s in suites:
        t0 = time.perf_counter()
        try:
            status, passed, metrics, note = RUNNERS[s](dsn, a)
        except Exception as e:                        # noqa: BLE001 — a crashing suite is a failed suite
            status, passed, metrics, note = "error", False, {"error": f"{type(e).__name__}: {e}"[:500]}, \
                traceback.format_exc(limit=3)[-800:]
        wall = round(time.perf_counter() - t0, 2)
        results[s] = {"status": status, "passed": passed, "wall_s": wall, **({"note": note} if note else {}),
                      "metrics": metrics}
        if status != "ran":     # ran suites record their own detailed row; skipped/error rows are written here
            _record(dsn, s, {"status": status, "reason": note, **metrics}, False, f"{status}: {note}"[:1000],
                    prompt_version=VERSION)
    gate_ok = all(results.get(g, {}).get("status") == "ran" and results[g]["passed"] for g in gate)
    summary = {"suites": {k: {kk: v.get(kk) for kk in ("status", "passed", "wall_s", "note")}
                          for k, v in results.items()},
               "gate": gate, "gate_passed": gate_ok, "mode": "live" if live else "offline",
               "wall_s": round(time.perf_counter() - t_all, 2)}
    _record(dsn, "nightly", summary, gate_ok, f"gate={','.join(gate)}", prompt_version=VERSION)
    return {"passed": gate_ok, **summary, "details": results}


def _guard_production(dsn: str, force: bool) -> None:
    if force:
        return
    if os.environ.get("BITEME_ENV") == "production" and dsn == os.environ.get("DATABASE_URL"):
        sys.exit("refusing to run evals against the production DATABASE_URL (use a staging DB, or --force)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=os.environ.get("BITEME_EVAL_DSN"))
    ap.add_argument("--suites", default=os.environ.get("BITEME_EVAL_SUITES", ",".join(ALL)))
    ap.add_argument("--gate", default=os.environ.get("BITEME_EVAL_GATE", "reco_rules,voice"))
    ap.add_argument("--live", action="store_true", help="voice suite with live Sarvam providers (needs a key)")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    if not a.dsn:
        ap.error("--dsn or BITEME_EVAL_DSN is required")
    _guard_production(a.dsn, a.force)
    suites = [s.strip() for s in a.suites.split(",") if s.strip()]
    bad = [s for s in suites if s not in RUNNERS]
    if bad:
        ap.error(f"unknown suites {bad}; known: {list(RUNNERS)}")
    gate = [g.strip() for g in a.gate.split(",") if g.strip()]
    out = run(a.dsn, suites, gate, live=a.live)
    print(json.dumps({k: v for k, v in out.items() if k != "details"}, indent=1, default=str))
    return 0 if out["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
