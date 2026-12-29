"""Repository behaviour against a migrated Postgres (see conftest)."""
import uuid
from datetime import date

import psycopg
import pytest
from psycopg.rows import dict_row

from app.db.repos.action_log import ActionLogRepo
from app.db.repos.context import ContextRepo, region_key
from app.db.repos.food_graph import FoodGraphRepo
from app.db.repos.memory import MemoryRepo
from app.db.repos.outbox import OutboxRepo
from app.db.repos.tasks import TaskRepo


# ---------------- tasks ----------------
def test_task_create_is_idempotent(conn, user):
    r = TaskRepo(conn)
    a = r.create(kind="home_reco", user_id=user, input={"q": 1}, idempotency_key="k1")
    b = r.create(kind="home_reco", user_id=user, input={"q": 2}, idempotency_key="k1")
    assert a["created"] and not b["created"] and a["id"] == b["id"] and b["input"] == {"q": 1}


def test_task_bad_kind_rejected_before_sql(conn, user):
    with pytest.raises(ValueError):
        TaskRepo(conn).create(kind="nope", user_id=user, input={})


def test_claim_steps_resume_and_events(conn, user):
    r = TaskRepo(conn)
    t = r.create(kind="menu_review", user_id=user, input={})
    c = r.claim("w1", kinds=["menu_review"])
    assert c["id"] == t["id"] and c["status"] == "running" and c["attempts"] == 1
    s1 = r.start_step(t["id"], 1, "classify", user_id=user, input_hash="h1")
    r.finish_step(t["id"], 1, "succeeded", output={"pages": 2})
    r.set_external_ref(t["id"], 2, "job-x")  # no row yet: harmless no-op
    r.start_step(t["id"], 2, "extract_p1", user_id=user, input_hash="h2")
    r.set_external_ref(t["id"], 2, "job-1")
    r.finish_step(t["id"], 2, "failed", error={"code": "timeout"})
    r.advance_cursor(t["id"], 1)
    # retry: step 1 with same hash is returned as succeeded (skip), step 2 runs again
    again1 = r.start_step(t["id"], 1, "classify", user_id=user, input_hash="h1")
    again2 = r.start_step(t["id"], 2, "extract_p1", user_id=user, input_hash="h2")
    assert again1["status"] == "succeeded" and again1["attempts"] == s1["attempts"]
    assert again2["status"] == "running" and again2["attempts"] == 2 and again2["external_ref"] == "job-1"
    e1 = r.append_event(t["id"], "task.started")
    e2 = r.append_event(t["id"], "step.started", {"step": 2})
    assert (e1["seq"], e2["seq"]) == (1, 2) and e1["user_id"] == user
    assert [e["seq"] for e in r.events_since(t["id"], 1)] == [2]


def test_retry_exhaustion_and_terminal_guard(conn, user):
    r = TaskRepo(conn)
    t = r.create(kind="resolve_dish", user_id=user, input={}, max_attempts=1)
    r.claim("w1", kinds=["resolve_dish"])
    f = r.retry_later(t["id"], {"code": "x"}, 0)
    assert f["status"] == "failed" and f["finished_at"] is not None
    assert r.set_status(t["id"], "succeeded") is None          # terminal: unchanged
    assert r.cancel(t["id"], user) is None
    res = r.resume(t["id"], user, {"hint": "dosa"})
    assert res["status"] == "queued" and res["max_attempts"] == 2 and res["input"]["hint"] == "dosa"
    assert t["id"] in [x["id"] for x in r.list_active(user)]


def test_claim_skip_locked_two_workers(migrated_dsn):
    """Two concurrent claimers never get the same task."""
    with psycopg.connect(migrated_dsn, row_factory=dict_row) as a, \
         psycopg.connect(migrated_dsn, row_factory=dict_row) as b:
        uid = uuid.uuid4()
        a.execute("insert into auth.users (id) values (%s)", (uid,))
        ids = [TaskRepo(a).create(kind="nightly_resolve", user_id=uid, input={})["id"] for _ in range(2)]
        a.commit()
        try:
            ta = TaskRepo(a).claim("wa", kinds=["nightly_resolve"])   # a holds its row lock (uncommitted)
            tb = TaskRepo(b).claim("wb", kinds=["nightly_resolve"])
            assert ta and tb and ta["id"] != tb["id"] and {ta["id"], tb["id"]} == set(ids)
        finally:
            a.rollback(); b.rollback()
            a.execute("delete from auth.users where id = %s", (uid,)); a.commit()


# ---------------- outbox ----------------
def test_outbox_dedupe_claim_dead(conn, user):
    o = OutboxRepo(conn, max_attempts=2)
    m = o.enqueue("push", {"title": "Lunch?"}, user_id=user, dedupe_key="fu:1")
    assert o.enqueue("push", {"title": "dup"}, user_id=user, dedupe_key="fu:1") is None
    got = o.claim_due(kinds=["push"])
    assert [g["id"] for g in got] == [m["id"]] and got[0]["status"] == "sending"
    assert o.mark_failed(m["id"], "503", backoff_seconds=0)["status"] == "pending"
    o.claim_due(kinds=["push"])
    assert o.mark_failed(m["id"], "503", backoff_seconds=0)["status"] == "dead"


# ---------------- action log ----------------
def test_action_idempotent_and_single_undo(conn, user):
    a = ActionLogRepo(conn)
    row, created = a.record(user_id=user, action="confirm_log", risk="reversible_write", channel="voice",
                            args={"draft_id": "d1"}, idempotency_key="i1", undo_payload={"meal_id": "m"})
    dup, created2 = a.record(user_id=user, action="confirm_log", risk="reversible_write", channel="ui",
                             args={}, idempotency_key="i1")
    assert created and not created2 and dup["id"] == row["id"] and dup["channel"] == "voice"
    assert a.last_undoable(user)["id"] == row["id"]
    assert a.claim_undo(row["id"], user)["undone_at"] is not None
    assert a.claim_undo(row["id"], user) is None                 # second undo refused
    assert a.last_undoable(user) is None


def test_action_undo_expired_and_reads_not_undoable(conn, user):
    a = ActionLogRepo(conn)
    row, _ = a.record(user_id=user, action="delete_meal", risk="reversible_write", channel="ui", args={},
                      idempotency_key="i2", undo_payload={"x": 1})
    conn.execute("update public.action_log set undo_expires_at = now() - interval '1 s' where id = %s", (row["id"],))
    assert a.claim_undo(row["id"], user) is None
    r2, _ = a.record(user_id=user, action="get_day", risk="read", channel="ui", args={}, idempotency_key="i3")
    assert r2["undo_expires_at"] is None and a.claim_undo(r2["id"], user) is None


# ---------------- memory ----------------
def test_conversation_working_patch(conn, user):
    m = MemoryRepo(conn)
    c = m.get_or_create_conversation(user, "voice")
    assert m.get_or_create_conversation(user, "voice")["id"] == c["id"]
    assert m.get_or_create_conversation(user, "text")["id"] != c["id"]
    u = m.update_working(c["id"], user, patch={"last_cards": ["a"], "draft": {"id": "d"}})
    u = m.update_working(c["id"], user, patch={"draft": None})
    assert u["working"] == {"last_cards": ["a"]} and u["turn_count"] == 2
    m.log_interaction(user, "user", "utterance", {"text": "hi"}, conversation_id=c["id"])
    m.log_interaction(user, "assistant", "reply", {"text": "hello"}, conversation_id=c["id"])
    assert [i["kind"] for i in m.recent_interactions(c["id"])] == ["utterance", "reply"]


def test_fact_supersede_reject_restore(conn, user):
    m = MemoryRepo(conn)
    f1, prev = m.upsert_fact(user, kind="stated", fact_key="dislike:mushroom", text="No mushrooms")
    assert prev is None
    f2, prev = m.upsert_fact(user, kind="stated", fact_key="dislike:mushroom", text="Hates mushrooms")
    assert prev["id"] == f1["id"] and [f["id"] for f in m.list_facts(user)] == [f2["id"]]
    assert m.set_fact_status(f1["id"], user, "active") is None     # f2 still active
    inf, _ = m.upsert_fact(user, kind="inferred", fact_key="routine:late_dinner", text="Late dinners", confidence=0.6)
    m.set_fact_status(inf["id"], user, "rejected")
    again, prev = m.upsert_fact(user, kind="inferred", fact_key="routine:late_dinner", text="Late dinners")
    assert again["id"] == inf["id"] and again["status"] == "rejected" and prev is None


# ---------------- food graph ----------------
def _food(conn, name="dal tadka", **kw):
    return conn.execute(
        """insert into public.foods (source, source_code, name, name_norm, aliases, family)
           values ('indb', %s, %s, %s, %s, %s) returning *""",
        (str(uuid.uuid4()), name.title(), name, kw.get("aliases", []), kw.get("family", "dal"))).fetchone()


def test_sources_seeded_and_web_upsert(conn):
    g = FoodGraphRepo(conn)
    assert g.dataset_source("indb") and g.dataset_source("usda_fndds")   # USDA sets share one URL: allowed
    a = g.upsert_web_source(url="https://ex.com/menu", title="A", publisher=None, attribution=None,
                            region_key="IN-KA-Bengaluru")
    b = g.upsert_web_source(url="https://ex.com/menu", title="B", publisher="Cafe", attribution=None, region_key=None)
    assert a["id"] == b["id"] and b["title"] == "B" and b["region_key"] == "IN-KA-Bengaluru"


def test_recipe_versioning_and_priority(conn):
    g = FoodGraphRepo(conn)
    f = _food(conn, aliases=["dal fry"])
    assert g.find_food_exact("dal fry")["id"] == f["id"]
    ing = conn.execute("insert into public.ingredients (canonical_name, name_norm) values ('Toor dal','toor dal') "
                       "returning id").fetchone()["id"]
    d1 = g.save_recipe(food_id=f["id"], origin="derived", lines=[{"ingredient_id": ing, "raw_name": "toor dal",
                                                                   "grams_raw": 60}])
    d2 = g.save_recipe(food_id=f["id"], origin="derived", lines=[{"ingredient_id": ing, "raw_name": "toor dal",
                                                                   "grams_raw": 70}])
    assert d2["version"] == 2 and g.active_recipe(f["id"])["id"] == d2["id"]
    i1 = g.save_recipe(food_id=f["id"], origin="indb", lines=[{"ingredient_id": ing, "raw_name": "Toor dal",
                                                                "grams_raw": 50}])
    act = g.active_recipe(f["id"])
    assert act["id"] == i1["id"] and act["lines"][0]["canonical_name"] == "Toor dal"
    with pytest.raises(ValueError):
        g.save_recipe(food_id=f["id"], origin="derived", lines=[])


def test_resolution_requires_sources_and_never_downgrades(conn):
    g = FoodGraphRepo(conn)
    src = [{"source_id": g.dataset_source("indb")["id"], "title": "INDB"}]
    with pytest.raises(ValueError):
        g.put_resolution(key_hash="k", query={}, provenance="indb", nutrition={"kcal": 1}, confidence=.9, sources=[])
    fin = g.put_resolution(key_hash="k", query={"dish": "dal"}, provenance="indb", nutrition={"kcal": 180},
                           confidence=.9, sources=src)
    same = g.put_resolution(key_hash="k", query={"dish": "dal"}, provenance="estimate", nutrition={"kcal": 999},
                            confidence=.3, sources=[], status="provisional")
    assert same["id"] == fin["id"] and same["nutrition"] == {"kcal": 180} and same["status"] == "final"


def test_embeddings_dims_guard_and_hnsw_index_used(conn):
    g = FoodGraphRepo(conn)
    for i in range(3):
        g.upsert_embedding("food", i, f"dish {i}", [float(i == j) for j in range(768)])
    hits = g.search_embeddings("food", [1.0] + [0.0] * 767, limit=2)
    assert hits[0]["entity_id"] == "0" and abs(hits[0]["similarity"] - 1) < 1e-6
    with pytest.raises(ValueError):
        g.search_embeddings("food", [1.0, 0.0])
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("""insert into public.food_embeddings (entity_type, entity_id, model, dims, content, embedding)
                        values ('food','x','embeddinggemma-2', 768, 'x', '[1,2,3]')""")
    conn.rollback()
    # On a tiny table the planner (rightly) prefers btree + sort. Forbid seqscan and sort to prove the
    # HNSW index MATCHES our query's expression + predicate (it is the only index that yields this order).
    conn.execute("set local enable_seqscan = off")
    conn.execute("set local enable_sort = off")
    plan = "\n".join(r["QUERY PLAN"] for r in conn.execute(
        """explain select entity_id from public.food_embeddings where entity_type='food' and model='embeddinggemma-2'
           order by embedding::vector(768) <=> %s::vector(768) limit 5""", ("[" + ",".join(["0"] * 768) + "]",)))
    assert "food_embeddings_gemma2_hnsw" in plan, plan


# ---------------- context ----------------
def test_location_rounding_consent_and_picks(conn, user):
    cx = ContextRepo(conn)
    assert region_key("in", "ka", "Bengaluru") == "IN-KA-Bengaluru" and region_key("US", "CA") == "US-CA"
    loc = cx.upsert_location(user, source="gps", country="IN", state="KA", city="Bengaluru", lat=12.971599, lon=77.594566)
    assert str(loc["lat_round"]) == "12.97" and loc["region_key"] == "IN-KA-Bengaluru"
    assert cx.set_consent(user, "gps")["location_consent"] is None
    assert cx.set_consent(user, "none")["location_consent"] == "gps" and cx.get_location(user) is None
    d = date(2026, 12, 28)
    cx.put_home_picks(user, d, "lunch", "h1", {"items": [1]})
    assert cx.get_home_picks(user, d, "lunch", "h1")["picks"] == {"items": [1]}
    assert cx.get_home_picks(user, d, "lunch", "h2") is None          # context changed -> miss
    assert cx.invalidate_home_picks(user, d) == 1


def test_preferences_min_evidence(conn, user):
    cx = ContextRepo(conn)
    cx.replace_preferences(user, [
        {"context_key": "season=monsoon", "subject_type": "family", "subject": "pakora", "count": 5, "smoothed_score": .7},
        {"context_key": "season=monsoon", "subject_type": "family", "subject": "soup", "count": 2, "smoothed_score": .9}])
    assert [p["subject"] for p in cx.top_preferences(user, ["season=monsoon"])] == ["pakora"]
    assert cx.replace_preferences(user, []) == 0 and cx.top_preferences(user, ["season=monsoon"]) == []


# ---------------- v1 rows survive the v3 constraint swap ----------------
def test_v1_values_still_valid_and_new_values_accepted(conn, user):
    s = conn.execute("insert into public.reco_sessions (user_id, kind) values (%s,'home') returning id",
                     (user,)).fetchone()["id"]
    for prov in ("demo", "usda", "web_published", "derived"):
        conn.execute("""insert into public.reco_items (session_id, user_id, tier, rank, name, nutrition, provenance)
                        values (%s,%s,'best',1,'x','{}',%s)""", (s, user, prov))
    conn.execute("""insert into public.meal_logs (user_id, local_date, slot, source, daypart, channel, company)
                    values (%s, current_date, 'dinner', 'assistant', 'late_night', 'ordered', 'guests')""", (user,))
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("insert into public.meal_logs (user_id, local_date, slot, source) values (%s, current_date, 'dinner', 'robot')",
                     (user,))


def test_reap_exhausted_lease(conn, user):
    r = TaskRepo(conn)
    t = r.create(kind="log_draft", user_id=user, input={}, max_attempts=1)
    r.claim("w1", kinds=["log_draft"])
    conn.execute("update public.ai_tasks set lease_until = now() - interval '1 s' where id = %s", (t["id"],))
    assert r.claim("w2", kinds=["log_draft"]) is None          # exhausted: not reclaimable
    assert r.reap_exhausted() >= 1 and r.get(t["id"])["status"] == "failed"


def test_trusted_domain_region_prefix_and_consent_guard(conn):
    conn.execute("""insert into public.trusted_domains (domain, category, region_key) values
                    ('thirdwavecoffee.in','chain_menu','IN'), ('local.example','chain_menu','IN-KA-Bengaluru')""")
    g = FoodGraphRepo(conn)
    assert g.is_trusted_domain("ThirdWaveCoffee.in", "IN-KA-Bengaluru")
    assert g.is_trusted_domain("local.example", "IN-KA-Bengaluru")
    assert g.is_trusted_domain("local.example", "US-CA") is None
    with pytest.raises(LookupError):
        ContextRepo(conn).set_consent(uuid.uuid4(), "gps")
