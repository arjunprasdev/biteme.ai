"""B6 acceptance + behaviour: Nutrition research agent on Managed Agents (scripted fake agent, real DB, real tools,
HTTP via TestClient, task runner). No live Sarvam call is made here."""
import datetime as dt
import json
import time
from dataclasses import replace

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.api.v3.runtime import build_runtime
from app.api.v3.standalone import create_app
from app.core.settings_v3 import get_settings
from app.db.repos.food_graph import FoodGraphRepo
from app.services.nutrition.compute import Line, choose_source, compute_lines
from app.services.nutrition.text import norm
from tests.b6_support import KOTHU, MUSHROOM, NO_PANEER, Crash, FakeFetcher, FakeResearchAgent, cleanup, seed_committed

PLANS = {"veg kothu parotta": KOTHU, "mushroom pepper fry": MUSHROOM, "paneer kothu parotta": NO_PANEER}


@pytest.fixture(scope="module")
def seeded(migrated_dsn):
    seed_committed(migrated_dsn)
    yield
    cleanup(migrated_dsn)


@pytest.fixture
def mk(migrated_dsn, monkeypatch, seeded):
    monkeypatch.setenv("BITEME_ENV", "test")
    get_settings.cache_clear()
    s = replace(get_settings(), inproc_worker=False, sse_poll_seconds=0.02, sse_max_seconds=3)

    def build(agent=None, fetcher=None):
        rt = build_runtime(s, dsn=migrated_dsn, services={"chat": None, "docai": None, "image_store": None,
                                                          "research_agent": agent, "page_fetcher": fetcher})
        rt.runner.backoff_base = 0
        return TestClient(create_app(rt)), rt
    yield build
    get_settings.cache_clear()
    cleanup(migrated_dsn)


def H(u, key=None):
    return {"X-Debug-User-Id": str(u), **({"Idempotency-Key": key} if key else {})}


def q(dsn, sql, *a):
    with psycopg.connect(dsn, row_factory=dict_row) as c:
        return c.execute(sql, a).fetchall()


def sse(text):
    out = []
    for block in text.split("\n\n"):
        d = dict(l.split(": ", 1) for l in block.splitlines() if l and not l.startswith(":") and ": " in l)
        if "data" in d:
            out.append({"id": int(d["id"]), "event": d["event"], "data": json.loads(d["data"])["data"]})
    return out


def drain(rt, kinds=("resolve_dish", "nightly_resolve"), n=8):
    for _ in range(n):
        if rt.runner.work_once(list(kinds)) is None:
            return


def resolve(client, user, dish):
    t0 = time.perf_counter()
    r = client.post("/api/actions/resolve_nutrition", json={"dish": dish}, headers=H(user))
    assert r.status_code == 200, r.text
    return r.json()["result"], time.perf_counter() - t0


# ---------------------------------------------------------------- acceptance
def test_unknown_dish_provisional_under_1s_then_upgraded_with_cited_sources(mk, cuser, migrated_dsn):
    agent = FakeResearchAgent(PLANS)
    client, rt = mk(agent)
    first, secs = resolve(client, cuser, "Veg kothu parotta")
    n = first["nutrition"]
    assert secs < 1.0, f"provisional answer took {secs:.2f}s"
    assert n["provenance"] == "estimate" and n["status"] == "provisional" and n["sources"] == []
    up = first["upgrade"]
    assert up["status"] == "researching" and up["events_url"].endswith("/events")
    assert agent.turn_inputs == []                       # nothing on the user-waiting path

    # the shared research task is visible to the user, holds no user id, and the job sent to the agent is clean
    t = client.get(f"/api/tasks/{up['task_id']}", headers=H(cuser)).json()
    assert t["kind"] == "resolve_dish"
    assert q(migrated_dsn, "select user_id from public.ai_tasks where id = %s", up["task_id"])[0]["user_id"] is None
    drain(rt)
    assert [set(json.loads(x)) for x in agent.turn_inputs] == [{"dish", "portion", "region_key"}]
    assert str(cuser) not in json.dumps(agent.turn_inputs)

    ev = sse(client.get(up["events_url"], headers=H(cuser)).text)
    upg = [e for e in ev if e["event"] == "value.upgraded"]
    assert len(upg) == 1 and upg[0]["data"]["resolution_id"] == n["resolution_id"]
    final = upg[0]["data"]["nutrition"]
    assert final["provenance"] == "derived" and final["status"] == "final"
    urls = [s.get("url") for s in final["sources"]]
    assert "https://www.archanaskitchen.com/kothu-parotta-recipe" in urls                       # cited web reference
    assert not any("example-blog" in (u or "") for u in urls)                                    # untrusted dropped
    assert any(s["title"] == "Indian Nutrient Databank" for s in final["sources"])              # composition source
    assert ev[-1]["event"] == "task.finished"
    # model chatter (with a number) is never stored anywhere
    assert not q(migrated_dsn, "select 1 from public.ai_task_events where data::text like '%%999 kcal%%'")
    assert not q(migrated_dsn, "select 1 from public.ai_task_steps where output::text like '%%999 kcal%%'")

    # asking again: same resolution, now final (upgraded in place)
    again, _ = resolve(client, cuser, "Veg kothu parotta")
    assert again["nutrition"]["resolution_id"] == n["resolution_id"]
    assert again["nutrition"]["provenance"] == "derived" and "upgrade" not in again

    # reference ingredients displayed match the computed numbers
    ex = client.post("/api/actions/explain_dish", json={"dish": "Veg kothu parotta"}, headers=H(cuser)).json()["result"]
    assert ex["ingredients_source"] == "derived recipe" and ex["recipe_known"]
    names = [i["name"] for i in ex["ingredients"]]
    assert "garlic" not in names and "cabbage" in names            # garlic was in 1 of 3 drafts; cabbage in 2 of 3
    with psycopg.connect(migrated_dsn, row_factory=dict_row) as c:
        repo = FoodGraphRepo(c)
        lines = []
        for r in repo.recipe_lines_with_nutrients(repo.active_recipe(ex["matched_food_id"])["id"]):
            chosen, _ = choose_source(r["sources"])
            lines.append(Line(r["ingredient_id"], r["raw_name"], float(r["grams_raw"]), chosen["per_100g"], "indb"))
        shown = {i["name"]: i["grams"] for i in ex["ingredients"]}
        assert {l.name: l.grams_raw for l in lines} == shown
        tot = compute_lines(lines).totals
    for k in ("kcal", "protein_g", "carbs_g", "fat_g"):
        assert abs(tot[k] - ex["nutrition"][k]) < 0.05, (k, tot[k], ex["nutrition"][k])
    sub = q(migrated_dsn, "select * from public.research_submissions where dish_norm = 'veg kothu parotta'")
    assert len(sub) == 1 and sub[0]["outcome"] == "accepted" and sub[0]["kind"] == "derived"
    assert "untrusted_source_dropped:example-blog.com" in sub[0]["reasons"]


def test_watching_tasks_get_value_upgraded_and_users_share_one_research_task(mk, cuser, migrated_dsn):
    from tests.b3_support import drop_user, make_user
    agent = FakeResearchAgent(PLANS)
    client, rt = mk(agent)
    other = make_user(migrated_dsn)
    try:
        d = client.post("/api/actions/draft_log", json={"text": "mushroom pepper fry"}, headers=H(cuser)).json()["result"]
        draft_id = d["draft_id"] if "draft_id" in d else d["card"]["draft_id"]
        item = (d.get("card") or d)["items"][0]
        assert item["nutrition"]["provenance"] == "estimate"
        second, _ = resolve(client, other, "Mushroom pepper fry")
        assert second["upgrade"]["task_id"]
        research = q(migrated_dsn, "select id from public.ai_tasks where kind = 'resolve_dish' and input->>'dish_norm' = %s",
                     "mushroom pepper fry")
        assert len(research) == 1 and str(research[0]["id"]) == second["upgrade"]["task_id"]   # joined, not duplicated
        drain(rt)
        assert len(agent.sessions) == 1
        ev = sse(client.get(f"/api/tasks/{draft_id}/events", headers=H(cuser)).text)
        upg = [e for e in ev if e["event"] == "value.upgraded"]
        assert upg and upg[0]["data"]["resolution_id"] == item["nutrition"]["resolution_id"]
        assert upg[0]["data"]["nutrition"]["provenance"] == "derived"
        assert q(migrated_dsn, "select notified_at from public.resolution_watchers where task_id = %s", draft_id)[0]["notified_at"]
        # the other user cannot read the first user's draft task
        assert client.get(f"/api/tasks/{draft_id}", headers=H(other)).status_code == 404
    finally:
        drop_user(migrated_dsn, other)


def test_rejected_record_is_logged_with_reasons_value_stays_provisional_and_cools_down(mk, cuser, migrated_dsn):
    agent = FakeResearchAgent(PLANS)
    client, rt = mk(agent)
    first, _ = resolve(client, cuser, "Paneer kothu parotta")
    drain(rt)
    subs = q(migrated_dsn, "select * from public.research_submissions where dish_norm = 'paneer kothu parotta' order by id")
    assert len(subs) == 2 and all(s["outcome"] == "rejected" for s in subs)            # agent retried once
    assert "missing_key_ingredient:paneer" in subs[0]["reasons"]
    t = q(migrated_dsn, "select status, result from public.ai_tasks where id = %s", first["upgrade"]["task_id"])[0]
    assert t["status"] == "succeeded" and t["result"]["outcome"] == "rejected" and t["result"]["upgraded"] == []
    again, _ = resolve(client, cuser, "Paneer kothu parotta")
    assert again["nutrition"]["provenance"] == "estimate" and "upgrade" not in again       # cool-down, no new task
    assert len(q(migrated_dsn, "select 1 from public.ai_tasks where input->>'dish_norm' = 'paneer kothu parotta'")) == 1


def test_crash_mid_research_reattaches_to_the_same_session(mk, cuser, migrated_dsn):
    agent = FakeResearchAgent(PLANS, crash_on="compute")
    client, rt = mk(agent)
    first, _ = resolve(client, cuser, "Veg kothu parotta")
    tid = first["upgrade"]["task_id"]
    with pytest.raises(Crash):
        rt.runner.work_once(["resolve_dish"])
    step = q(migrated_dsn, "select status, external_ref from public.ai_task_steps where task_id = %s and name = 'research'", tid)[0]
    assert step["status"] == "running" and step["external_ref"] == "sess-1"                # saved before streaming
    with psycopg.connect(migrated_dsn) as c:                                              # the dead worker's lease lapses
        c.execute("update public.ai_tasks set lease_until = now() - interval '1 second' where id = %s", (tid,))
        c.commit()
    drain(rt)
    assert list(agent.sessions) == ["sess-1"]                                             # no second session
    assert json.loads(agent.turn_inputs[1]).get("continue") is True
    t = q(migrated_dsn, "select status, result from public.ai_tasks where id = %s", tid)[0]
    assert t["status"] == "succeeded" and t["result"]["outcome"] == "accepted"
    assert len(q(migrated_dsn, "select 1 from public.research_submissions where task_id = %s", tid)) == 1


def test_identifier_like_tool_arguments_are_refused_not_executed(mk, cuser, migrated_dsn):
    plans = {**PLANS, "veg kothu parotta": {**KOTHU, "leak": True}}
    agent = FakeResearchAgent(plans)
    client, rt = mk(agent)
    first, _ = resolve(client, cuser, "Veg kothu parotta")
    drain(rt)
    t = q(migrated_dsn, "select result from public.ai_tasks where id = %s", first["upgrade"]["task_id"])[0]
    assert t["result"]["outcome"] == "accepted"
    trace = q(migrated_dsn, "select output from public.ai_task_steps where task_id = %s and name = 'research'",
              first["upgrade"]["task_id"])[0]["output"]["trace"]
    assert [x["ok"] for x in trace[:3]] == [True, True, False]                            # the leaky call was refused


def test_web_published_panel_is_verified_on_the_page(mk, cuser, migrated_dsn):
    url = "https://www.chaipoint.com/menu/masala-chai-regular"
    good = {"url": url, "title": "Masala chai (regular)", "brand": "Chai Point", "serving_desc": "1 cup (150 ml)",
            "serving_g": 150, "kcal": 95, "protein_g": 2.8, "carbs_g": 14, "fat_g": 3.1}
    fetcher = FakeFetcher({url: "Masala Chai Regular 150 ml Energy 95 kcal Protein 2.8 g Carbohydrate 14 g Fat 3.1 g"})
    agent = FakeResearchAgent({"chai point masala chai": {"panel": good},
                               "chai point ginger chai": {"panel": {**good, "kcal": 120}}})
    client, rt = mk(agent, fetcher)
    # B8: jobs now carry the user's real region; chaipoint.com is trusted for IN-KA-Bengaluru only
    import psycopg
    with psycopg.connect(migrated_dsn) as c:
        c.execute("update public.profiles set home_city = 'Bengaluru', region_state = 'KA' where user_id = %s", (cuser,))
    a, _ = resolve(client, cuser, "Chai Point masala chai")
    b, _ = resolve(client, cuser, "Chai Point ginger chai")
    drain(rt)
    ok = q(migrated_dsn, "select * from public.research_submissions where dish_norm = 'chai point masala chai'")[0]
    bad = q(migrated_dsn, "select * from public.research_submissions where dish_norm = 'chai point ginger chai'")[0]
    assert ok["outcome"] == "accepted" and ok["kind"] == "web_published" and ok["product_id"]
    assert bad["outcome"] == "rejected" and "panel_value_not_on_page:kcal" in bad["reasons"]
    again, _ = resolve(client, cuser, "Chai Point masala chai")
    n = again["nutrition"]
    assert n["provenance"] == "web_published" and n["kcal"] == 95 and n["sources"][0]["url"] == url
    assert again["nutrition"]["resolution_id"] == a["nutrition"]["resolution_id"]
    still, _ = resolve(client, cuser, "Chai Point ginger chai")
    assert still["nutrition"]["provenance"] == "estimate"


def test_dish_that_became_resolvable_skips_the_agent(mk, cuser, migrated_dsn):
    agent = FakeResearchAgent(PLANS)
    client, rt = mk(agent)
    first, _ = resolve(client, cuser, "Mushroom pepper fry")
    with psycopg.connect(migrated_dsn) as c:                     # e.g. the INDB ingest ran in the meantime
        c.execute("""insert into public.foods (source, source_code, name, name_norm, serving_g, kcal_100, protein_100,
                                               carbs_100, fat_100, kcal_serving, protein_serving, carbs_serving, fat_serving)
                     values ('indb', 'B6TEST1', 'Mushroom pepper fry', 'mushroom pepper fry', 150, 80, 3, 6, 5,
                             120, 4.5, 9, 7.5)""")
        c.commit()
    drain(rt)
    assert agent.turn_inputs == []
    r = q(migrated_dsn, "select result from public.ai_tasks where id = %s", first["upgrade"]["task_id"])[0]["result"]
    assert r["outcome"] == "already_resolvable" and r["upgraded"][0]["provenance"] == "indb"


def test_without_research_agent_no_task_is_started(mk, cuser, migrated_dsn):
    client, rt = mk(None)
    r, _ = resolve(client, cuser, "Veg kothu parotta")
    assert r["nutrition"]["provenance"] == "estimate" and "upgrade" not in r
    assert not q(migrated_dsn, "select 1 from public.ai_tasks where kind = 'resolve_dish'")


def test_nightly_research_once_per_day_for_top_dishes(mk, cuser, migrated_dsn, monkeypatch):
    from app.services.research.nightly import maybe_start
    agent = FakeResearchAgent(PLANS)
    client, rt = mk(None)                                         # estimates recorded while no agent was configured
    for dish in ("Veg kothu parotta", "Veg kothu parotta", "Mushroom pepper fry"):
        resolve(client, cuser, dish)
    svc = {"research_agent": agent}
    with psycopg.connect(migrated_dsn, row_factory=dict_row) as c:
        assert maybe_start(c, svc, now=dt.datetime(2026, 12, 29, 10, tzinfo=dt.timezone.utc)) is None   # before 21 UTC
        t1 = maybe_start(c, svc, now=dt.datetime(2026, 12, 29, 21, 5, tzinfo=dt.timezone.utc))
        t2 = maybe_start(c, svc, now=dt.datetime(2026, 12, 29, 23, 0, tzinfo=dt.timezone.utc))
        c.commit()
    assert t1["id"] == t2["id"]                                   # idempotent per UTC day
    rt.runner.services["research_agent"] = agent
    drain(rt, kinds=("nightly_resolve",))
    out = q(migrated_dsn, "select result from public.ai_tasks where id = %s", t1["id"])[0]["result"]
    started = [s["dish"] for s in out["started"]]
    assert {"Mushroom pepper fry", "Veg kothu parotta"} <= set(started)      # other suites' estimates may also rank
    assert started.index("Veg kothu parotta") < started.index("Mushroom pepper fry")   # 2 requests outrank 1
    drain(rt, n=40)
    assert q(migrated_dsn, """select count(*) n from public.nutrition_resolutions
                              where status = 'final' and provenance = 'derived'""")[0]["n"] >= 2


def test_deploy_gate_requires_a_passing_agent_eval_for_the_exact_version(mk, migrated_dsn):
    from evals.nutrition_accuracy import evaluate_agent
    from scripts.deploy_research_agent import GateClosed, current, deploy

    class FakeAdmin:
        def __init__(self):
            self.calls = []

        def request(self, method, path, **kw):
            self.calls.append((method, path))
            return {"id": "agent-123"} if (method, path) == ("POST", "/v2/agents") else {}
    with psycopg.connect(migrated_dsn, row_factory=dict_row) as c:
        # a held-out INDB dish with a recipe the agent will rebuild blind
        ids = {r["name_norm"]: r["id"] for r in c.execute("select id, name_norm from public.ingredients").fetchall()}
        f = c.execute("""insert into public.foods (source, source_code, name, name_norm, serving_g, kcal_100, protein_100,
                                                   carbs_100, fat_100) values ('indb', 'B6TEST2', 'Veg kothu parotta',
                         'veg kothu parotta', 250, 240, 5.4, 39, 6.9) returning id""").fetchone()["id"]
        FoodGraphRepo(c).save_recipe(food_id=f, origin="indb", lines=[
            {"ingredient_id": ids[norm(n)], "raw_name": n, "grams_raw": g} for n, g in
            (("Refined wheat flour (maida)", 120), ("Sunflower oil", 15), ("Onion", 60), ("Tomato", 50), ("Cabbage", 45))])
        admin = FakeAdmin()
        with pytest.raises(GateClosed):
            deploy(c, admin, promote=True)
        assert admin.calls == []
        _, _, version = current(c, name="x")
        m = evaluate_agent(c, FakeResearchAgent(PLANS), n=5, agent_version=version,
                           limits={"accept_rate": 0.9, "kcal100_mape": 0.3, "macro_share_mae": 0.08,
                                   "ingredient_overlap": 0.4})
        assert m["n"] == 1 and m["accept_rate"] == 1.0 and m["passed"], m
        assert c.execute("select 1 from public.foods where source = 'derived'").fetchone() is None    # dry run wrote nothing
        out = deploy(c, admin, promote=True)
        assert out["agent_version"] == version and out["agent_id"] == "agent-123"
        assert ("POST", "/v2/agents/agent-123/deploy") in admin.calls
        # a new trusted domain changes the version → the gate closes again
        c.execute("insert into public.trusted_domains (domain, category) values ('new-site.in', 'recipe_publisher')")
        with pytest.raises(GateClosed):
            deploy(c, FakeAdmin(), promote=True)
        c.rollback()
