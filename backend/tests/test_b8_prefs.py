"""B8 habit builder extension on a real DB (one rolled-back transaction per test)."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from psycopg.types.json import Jsonb

from app.db.repos.memory import MemoryRepo
from app.services.personal import context_prefs
from app.services.reco import service


@pytest.fixture
def seeded(conn):
    from evals.catalog_fixture import seed_catalog
    from scripts.seed_rules import seed
    seed(conn)
    seed_catalog(conn)
    return conn


def mk_user(conn):
    uid = uuid.uuid4()
    conn.execute("insert into auth.users (id) values (%s)", (uid,))
    conn.execute("insert into public.profiles (user_id, diet_pref, region_state) values (%s, 'veg', 'KA')", (uid,))
    conn.execute("insert into public.goals (user_id, type, targets) values (%s, 'maintain', %s)",
                 (uid, Jsonb({"kcal": 2000, "protein_g": 70})))
    return uid


def log(conn, uid, food_name, d: date, daypart: str, slot: str):
    f = conn.execute("select id, name from public.foods where name = %s and source = 'demo'", (food_name,)).fetchone()
    m = conn.execute(
        """insert into public.meal_logs (user_id, eaten_at, local_date, slot, source, daypart, day_type, season)
           values (%s, %s, %s, %s, 'manual', %s, 'weekday', 'winter') returning id""",
        (uid, datetime(d.year, d.month, d.day, 12, tzinfo=timezone.utc), d, slot, daypart)).fetchone()
    conn.execute("""insert into public.meal_log_items (meal_log_id, user_id, name, food_id, nutrition, provenance)
                    values (%s, %s, %s, %s, %s, 'demo')""",
                 (m["id"], uid, f["name"], f["id"], Jsonb({"kcal": 200, "provenance": "demo", "confidence": 0.5})))


def history(conn, uid):
    start = date.today() - timedelta(days=40)
    for w in range(4):                                       # 4 weeks: dal at dinner, idli at breakfast
        for k in range(2):
            d = start + timedelta(days=7 * w + k)
            log(conn, uid, "Dal tadka", d, "evening", "dinner")
            log(conn, uid, "Idli", d, "morning", "breakfast")


def evening(monkeypatch):
    monkeypatch.setattr(context_prefs, "keys_for_now", lambda *a, **k: ["daypart=evening", "day_type=weekday"])


def test_rebuild_writes_shrunk_stats_and_pattern_facts(seeded, monkeypatch):
    uid = mk_user(seeded)
    history(seeded, uid)
    out = context_prefs.rebuild(seeded, uid)
    assert out["stats"] > 0 and out["patterns"] >= 2
    rows = {(r["context_key"], r["subject"]): r for r in seeded.execute(
        "select * from public.preference_stats where user_id = %s and subject_type = 'family'", (uid,)).fetchall()}
    ev = rows[("daypart=evening", "dal")]
    assert ev["count"] == 8 and float(rows[("all", "dal")]["smoothed_score"]) == 0.5
    assert 0.5 < float(ev["smoothed_score"]) < 1.0 and len(ev["evidence_ids"]) == 8         # shrunk, with evidence
    pats = {f["fact_key"]: f for f in MemoryRepo(seeded).list_facts(uid, "inferred")}
    p = pats["pattern:daypart=evening:family:dal"]
    assert p["text"] == "You often have dal in the evening (8 meals)" and p["source"] == "habit_builder"
    assert len(p["evidence_ids"]) == 8
    # rebuilding again updates in place (no churn of fact rows)
    context_prefs.rebuild(seeded, uid)
    assert MemoryRepo(seeded).list_facts(uid, "inferred")[0]["id"] in {f["id"] for f in pats.values()}
    n = seeded.execute("select count(*) as n from public.user_memory where user_id = %s", (uid,)).fetchone()["n"]
    assert n == len(pats)


def test_context_fit_explains_ranking_and_rejected_patterns_never_nudge(seeded, monkeypatch):
    uid = mk_user(seeded)
    history(seeded, uid)
    context_prefs.rebuild(seeded, uid)
    evening(monkeypatch)
    out = service.run(seeded, uid, context="home", slot="dinner", persist=False)
    dal_items = [i for i in out["card"]["items"] if "dal" in i["title"].lower()]
    assert dal_items and any("You often have dal in the evening (8 meals)" in i["reasons"] for i in dal_items)

    # the user says "not me" → rejected: no evidence, no boost, and the next rebuild does not bring it back
    pid = next(f["id"] for f in MemoryRepo(seeded).list_facts(uid, "inferred")
               if f["fact_key"] == "pattern:daypart=evening:family:dal")
    MemoryRepo(seeded).set_fact_status(pid, uid, "rejected")
    fit = context_prefs.ContextFit(seeded, uid, ["daypart=evening"])
    from app.services.reco.engine import Candidate, Combo
    assert fit(Combo([("main", Candidate("Dal tadka", "dal", "main"))], None)) == (0.0, None)
    out2 = service.run(seeded, uid, context="home", slot="dinner", persist=False)
    assert not any("You often have dal" in r for i in out2["card"]["items"] for r in i["reasons"])
    context_prefs.rebuild(seeded, uid)
    st = seeded.execute("select status from public.user_memory where user_id = %s and fact_key = %s",
                        (uid, "pattern:daypart=evening:family:dal")).fetchall()
    assert [r["status"] for r in st] == ["rejected"]


def test_min_support_no_pattern_from_one_week(seeded):
    uid = mk_user(seeded)
    d = date.today() - timedelta(days=3)
    for i in range(3):
        log(seeded, uid, "Poha", d, "morning", "breakfast")
        log(seeded, uid, "Rajma", d, "evening", "dinner")
    out = context_prefs.rebuild(seeded, uid)
    assert out["patterns"] == 0
    assert not seeded.execute("""select 1 from public.preference_stats where user_id = %s
                                 and context_key <> 'all'""", (uid,)).fetchall()


def test_habit_rebuild_sender_runs_v1_then_prefs_then_schedules_picks(seeded):
    from app.api.v3.runtime import _habit_rebuild
    uid = mk_user(seeded)
    history(seeded, uid)
    called = []
    _habit_rebuild(lambda c, u: called.append(u))(seeded, uid)
    assert called == [uid]
    assert seeded.execute("select count(*) as n from public.preference_stats where user_id = %s",
                          (uid,)).fetchone()["n"] > 0
    t = seeded.execute("select input from public.ai_tasks where user_id = %s and kind = 'precompute_picks'",
                       (uid,)).fetchall()
    assert len(t) == 1 and t[0]["input"]["reason"] == "habits_rebuild"


def test_recall_by_place_time_and_dish(seeded):
    from app.actions.executor import ActionExecutor
    import app.api.v3.runtime  # noqa: F401  registers handlers
    uid = mk_user(seeded)
    d = date.today() - timedelta(days=2)
    log(seeded, uid, "Fish curry", d, "evening", "dinner")
    seeded.execute("update public.meal_logs set place_region_key = 'IN-GA-Panaji', is_travel = true where user_id = %s",
                   (uid,))
    log(seeded, uid, "Idli", date.today(), "morning", "breakfast")
    ex = ActionExecutor({})
    r = ex.execute(seeded, user_id=uid, name="recall", args={"query": "what did I eat in Goa"}, channel="ui", idempotency_key=None)["result"]
    assert r["count"] == 1 and r["meals"][0]["items"] == ["Fish curry"] and r["meals"][0]["place"] == "Panaji"
    r = ex.execute(seeded, user_id=uid, name="recall", args={"query": "idli"}, channel="ui", idempotency_key=None)["result"]
    assert [m["items"] for m in r["meals"]] == [["Idli"]]
    r = ex.execute(seeded, user_id=uid, name="recall", args={"query": "what did I have yesterday"}, channel="ui", idempotency_key=None)["result"]
    assert r["count"] == 0
    p = ex.execute(seeded, user_id=uid, name="my_patterns", args={}, channel="ui", idempotency_key=None)["result"]
    assert p["patterns"] == []
