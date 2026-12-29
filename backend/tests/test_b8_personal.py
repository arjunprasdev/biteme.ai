"""B8 acceptance over HTTP (real DB, task worker driven by the test): location changes candidates and source
chips; Home picks served from cache; memory CRUD changes the next recommendation; meal context on logs."""
from __future__ import annotations

import time
import uuid
from dataclasses import replace

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.api.v3.runtime import build_runtime
from app.api.v3.standalone import create_app
from app.core.settings_v3 import get_settings
from tests.b4_support import seed_catalog_committed, set_profile, unseed_catalog
from tests.b8_support import seed_b8_committed, unseed_b8

BLR, SJC = (12.9716, 77.5946), (37.3382, -121.8863)


@pytest.fixture(scope="module")
def catalog(migrated_dsn):
    st = seed_catalog_committed(migrated_dsn)
    seed_b8_committed(migrated_dsn)
    yield
    unseed_b8(migrated_dsn)
    unseed_catalog(migrated_dsn, st)


@pytest.fixture
def app(migrated_dsn, monkeypatch, catalog):
    monkeypatch.setenv("BITEME_ENV", "test")
    get_settings.cache_clear()
    s = replace(get_settings(), inproc_worker=False, sse_poll_seconds=0.02, sse_max_seconds=3)
    rt = build_runtime(s, dsn=migrated_dsn, services={"chat": None, "docai": None, "image_store": None,
                                                      "research_agent": None, "ip_geo": None})
    rt.runner.backoff_base = 0
    yield TestClient(create_app(rt)), rt
    get_settings.cache_clear()


def H(u, key=None, **extra):
    return {"X-Debug-User-Id": str(u), **({"Idempotency-Key": key} if key else {}), **extra}


def q(dsn, sql, *a):
    with psycopg.connect(dsn, row_factory=dict_row) as c:
        return c.execute(sql, a).fetchall()


def act(client, user, name, args, key=None):
    r = client.post(f"/api/actions/{name}", json=args, headers=H(user, key or uuid.uuid4().hex))
    assert r.status_code == 200, r.text
    return r.json()


def drain(rt, kinds=("precompute_picks", "log_draft"), n=10):
    for _ in range(n):
        if rt.runner.work_once(list(kinds)) is None:
            return


def reco(client, user, slot="dinner"):
    return act(client, user, "recommend_meals", {"context": "home", "slot": slot})["result"]


def titles(r):
    return [i["title"] for i in r["card"]["items"]]


# ---------------------------------------------------------------- acceptance 1: place changes candidates + chips
def test_same_query_bengaluru_vs_us_ca_changes_candidates_and_source_chips(app, cuser, migrated_dsn):
    client, rt = app
    set_profile(migrated_dsn, cuser, diet="veg", region_state="KA")
    r = client.put("/api/me/location", json={"consent": "gps", "lat": BLR[0], "lon": BLR[1]}, headers=H(cuser))
    assert r.status_code == 200, r.text
    loc = r.json()["location"]
    assert loc["region_key"] == "IN-KA-Bengaluru" and loc["source"] == "gps" and loc["label"] == "Bengaluru"
    assert r.json()["action"]["undo"]                                          # consent change is undoable
    row = q(migrated_dsn, "select lat_round, lon_round from public.user_locations where user_id = %s", cuser)[0]
    assert float(row["lat_round"]) == 12.97 and float(row["lon_round"]) == 77.59    # rounded, never raw

    a = act(client, cuser, "resolve_nutrition", {"dish": "Vegetable fried rice"})["result"]
    reco_blr = reco(client, cuser)

    r = client.put("/api/me/location", json={"lat": SJC[0], "lon": SJC[1]}, headers=H(cuser))
    assert r.json()["location"]["region_key"] == "US-CA-San Jose"
    b = act(client, cuser, "resolve_nutrition", {"dish": "Vegetable fried rice"})["result"]
    reco_us = reco(client, cuser)

    # source ordering + chips
    assert a["nutrition"]["provenance"] == "indb" and b["nutrition"]["provenance"] == "usda"
    assert a["nutrition"]["kcal"] != b["nutrition"]["kcal"]
    assert a["card"]["label"] == "INDB · Based on India sources" and a["card"]["place"] == "India"
    assert b["card"]["label"] == "USDA · Based on US sources" and b["card"]["place"] == "US"
    # candidates
    t_blr, t_us = titles(reco_blr), titles(reco_us)
    assert t_blr != t_us
    assert reco_blr["context"]["region_key"] == "IN-KA-Bengaluru" and reco_us["context"]["region_key"] == "US-CA-San Jose"
    south = ("sambar", "idli", "dosa", "poriyal", "rasam", "bisi bele", "curd rice")
    assert any(any(w in t.lower() for w in south) for t in t_blr[:3]), t_blr
    blr_reasons = [x for i in reco_blr["card"]["items"] for x in i["reasons"]]
    assert "popular where you are" in blr_reasons
    glob = ("burger", "pasta", "sandwich", "pizza", "noodle", "ramen", "soba", "penne")

    def first_global(ts):
        return next((i for i, t in enumerate(ts) if any(w in t.lower() for w in glob)), 99)
    assert first_global(t_us) < first_global(t_blr), (t_blr, t_us)
    us_chips = {i["source_chip"]["label"] for i in reco_us["card"]["items"] if i.get("source_chip")}
    blr_chips = {i["source_chip"]["label"] for i in reco_blr["card"]["items"] if i.get("source_chip")}
    assert us_chips != blr_chips and any("Based on US sources" in l for l in us_chips), (blr_chips, us_chips)


def test_location_precedence_consent_and_fallbacks(app, cuser, migrated_dsn):
    client, rt = app
    set_profile(migrated_dsn, cuser, region_state="TN")
    # no consent: GPS ignored → profile (state level)
    r = client.put("/api/me/location", json={"lat": SJC[0], "lon": SJC[1]}, headers=H(cuser)).json()["location"]
    assert r["source"] == "profile" and r["region_key"] == "IN-TN" and "gps_ignored_no_consent" in r["notes"]

    class Geo:
        calls = []

        def lookup(self, ip):
            Geo.calls.append(ip)
            from app.services.personal.location import IpPlace
            return IpPlace("IN", "MH", "Mumbai")
    rt.services["ip_geo"] = Geo()
    # ip_only consent + a public IP (trusted proxy header) → IP location
    import os
    os.environ["BITEME_TRUST_PROXY"] = "1"
    try:
        r = client.put("/api/me/location", json={"consent": "ip_only"},
                       headers=H(cuser, **{"X-Forwarded-For": "8.8.8.8"})).json()["location"]
        assert r["source"] == "ip" and r["region_key"] == "IN-MH-Mumbai" and Geo.calls == ["8.8.8.8"]
        # private address → never sent to the provider → profile
        r = client.put("/api/me/location", json={}, headers=H(cuser, **{"X-Forwarded-For": "10.0.0.7"})).json()
        assert r["location"]["source"] == "profile" and len(Geo.calls) == 1
    finally:
        os.environ.pop("BITEME_TRUST_PROXY")
    # GPS far from every known city is not guessed
    client.put("/api/me/location", json={"consent": "gps"}, headers=H(cuser))
    r = client.put("/api/me/location", json={"lat": -45.0, "lon": 170.0}, headers=H(cuser)).json()["location"]
    assert "gps_unmatched" in r["notes"] and r["source"] == "profile"
    # consent 'none' deletes the stored location; set_location undo restores it
    client.put("/api/me/location", json={"lat": BLR[0], "lon": BLR[1]}, headers=H(cuser))
    res = client.put("/api/me/location", json={"consent": "none"}, headers=H(cuser)).json()
    assert res["location"]["source"] == "profile"
    assert q(migrated_dsn, "select location_consent from public.profiles where user_id = %s", cuser)[0][
        "location_consent"] == "none"
    u = client.post(f"/api/actions/{res['action']['action_id']}/undo", headers=H(cuser))
    assert u.status_code == 200, u.text
    row = q(migrated_dsn, "select region_key, source from public.user_locations where user_id = %s", cuser)[0]
    assert row == {"region_key": "IN-KA-Bengaluru", "source": "gps"}
    assert q(migrated_dsn, "select location_consent from public.profiles where user_id = %s", cuser)[0][
        "location_consent"] == "gps"


# ---------------------------------------------------------------- acceptance 2: Home picks instant from cache
def test_home_picks_precomputed_then_instant_and_refreshed_after_a_log(app, cuser, migrated_dsn):
    client, rt = app
    set_profile(migrated_dsn, cuser, region_state="KA")
    r = client.get("/api/home-picks?slot=lunch", headers=H(cuser)).json()
    assert r["status"] == "missing" and r["picks"] is None and r["task_id"]          # app open → precompute
    assert not client.get("/api/tasks/active", headers=H(cuser)).json()["tasks"]       # never a resume card
    drain(rt)
    t0 = time.perf_counter()
    warm = client.get("/api/home-picks?slot=lunch", headers=H(cuser)).json()
    wall_ms = (time.perf_counter() - t0) * 1000
    assert warm["status"] == "fresh" and warm["picks"]["card"]["items"]
    assert warm["served_ms"] < 50, warm["served_ms"]                                   # one PK read, no ranking
    print(f"\nhome-picks warm: served_ms={warm['served_ms']} wall_ms={wall_ms:.1f}")
    nxt = q(migrated_dsn, "select input from public.ai_tasks where user_id = %s and kind = 'precompute_picks' "
                          "and status = 'queued'", cuser)
    assert [t["input"]["slot"] for t in nxt] == ["snack"]                               # next slot anticipated
    drain(rt)
    # a confirmed log changes intake → rows expire (still served, marked stale) + a precompute is queued
    d = act(client, cuser, "draft_log", {"text": "2 idli and sambar", "slot": "lunch"})["result"]
    drain(rt, ("log_draft",))
    act(client, cuser, "confirm_log", {"draft_id": d["task_id"]})
    stale = client.get("/api/home-picks?slot=lunch", headers=H(cuser)).json()
    assert stale["status"] == "stale" and stale["picks"]["card"]["items"]
    drain(rt)
    fresh = client.get("/api/home-picks?slot=lunch", headers=H(cuser)).json()
    assert fresh["status"] == "fresh" and fresh["context_hash"] != warm["context_hash"]
    assert fresh["picks"]["context"]["eaten"]["kcal"] > 0
    # slot change → that slot is computed on demand
    assert client.get("/api/home-picks?slot=dinner", headers=H(cuser)).json()["status"] in ("missing", "fresh")


# ---------------------------------------------------------------- acceptance 3: memory CRUD affects the next reco
def _has(r, word):
    return any(word in (i["title"] + " " + " ".join(c["name"] for c in i["components"])).lower()
               for i in r["card"]["items"])


def test_memory_crud_changes_the_next_recommendation(app, cuser, migrated_dsn):
    client, rt = app
    set_profile(migrated_dsn, cuser, diet="veg", region_state="KA")
    before = reco(client, cuser)
    assert _has(before, "paneer"), titles(before)

    rem = act(client, cuser, "remember_preference", {"fact": "I don't eat paneer"})
    assert rem["undo"] and rem["result"]["facts"][0]["fact_key"] == "dislike:paneer"
    facts = client.get("/api/memory", headers=H(cuser)).json()["facts"]
    assert [f["fact_key"] for f in facts] == ["dislike:paneer"]
    mid = facts[0]["id"]
    after = reco(client, cuser)
    assert not _has(after, "paneer") and any("you avoid paneer" in e["reason"] for e in after["card"]["excluded"])

    # correct it (PUT): now mushrooms, paneer comes back
    r = client.put(f"/api/memory/{mid}", json={"text": "I don't eat mushrooms"}, headers=H(cuser))
    assert r.status_code == 200 and r.json()["fact"]["fact_key"] == "dislike:mushroom"
    assert _has(reco(client, cuser), "paneer")
    new_id = r.json()["fact"]["id"]
    # stated facts cannot be 'rejected' (only inferred patterns)
    assert client.put(f"/api/memory/{new_id}", json={"status": "rejected"}, headers=H(cuser)).status_code == 422

    # the orchestrator's read view carries the stated fact
    from app.services.personal.memory import orchestrator_view
    with psycopg.connect(migrated_dsn, row_factory=dict_row) as c:
        assert orchestrator_view(c, cuser) == ["I don't eat mushrooms"]

    # DELETE = forget_preference (undoable)
    d = client.delete(f"/api/memory/{new_id}", headers=H(cuser))
    assert d.status_code == 200 and d.json()["undo"]
    assert client.get("/api/memory", headers=H(cuser)).json()["facts"] == []
    u = client.post(f"/api/actions/{d.json()['action_id']}/undo", headers=H(cuser))
    assert u.status_code == 200 and [f["id"] for f in client.get("/api/memory", headers=H(cuser)).json()["facts"]] == [new_id]

    # remember undo removes the fact and restores the previous one with the same key
    a1 = act(client, cuser, "remember_preference", {"fact": "I'm allergic to peanuts"})
    a2 = act(client, cuser, "remember_preference", {"fact": "I am allergic to peanuts!"})
    client.post(f"/api/actions/{a2['action_id']}/undo", headers=H(cuser))
    keys = {f["fact_key"]: f["id"] for f in client.get("/api/memory", headers=H(cuser)).json()["facts"]}
    assert keys["allergy:peanut"] == a1["result"]["facts"][0]["id"]


# ---------------------------------------------------------------- meal context on every log
def test_meal_context_captured_on_logs_including_travel(app, cuser, migrated_dsn):
    client, rt = app
    set_profile(migrated_dsn, cuser, region_state="KA")
    client.put("/api/me/location", json={"consent": "gps", "lat": SJC[0], "lon": SJC[1]}, headers=H(cuser))
    d = act(client, cuser, "draft_log", {"text": "veggie burger", "slot": "dinner"})["result"]
    drain(rt, ("log_draft",))
    bad = client.post("/api/actions/confirm_log", json={"draft_id": d["task_id"], "context": {"company": "boss"}},
                      headers=H(cuser, "k1"))
    assert bad.status_code == 422
    act(client, cuser, "confirm_log", {"draft_id": d["task_id"], "context": {"company": "friends", "occasion": "birthday"}})
    m = q(migrated_dsn, """select daypart, day_type, season, place_region_key, is_travel, channel, company, occasion
                            from public.meal_logs where user_id = %s""", cuser)[0]
    assert m["place_region_key"] == "US-CA-San Jose" and m["is_travel"] is True
    assert m["company"] == "friends" and m["occasion"] == "birthday" and m["channel"] == "cooked"
    assert m["daypart"] in ("early_morning", "morning", "midday", "afternoon", "evening", "late_night")
    assert m["day_type"] in ("weekday", "weekend")
    from datetime import date
    month = date.today().month
    assert m["season"] == {12: "winter", 1: "winter", 2: "winter", 6: "summer", 7: "summer", 8: "summer"}.get(month)
