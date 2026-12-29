"""B9 with a real database: per-user rate limits over HTTP/WS, ai_usage rows per task/step, retention policy,
nightly eval recording, structured step logs, retention inside the dispatch cycle."""
from __future__ import annotations

import io
import json
import time
import uuid
from dataclasses import replace

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from starlette.websockets import WebSocketDisconnect

from app.api.v3.runtime import build_runtime
from app.api.v3.standalone import create_app
from app.core import obs, usage
from app.core.settings_v3 import get_settings
from app.services import retention
from evals.voice_support import FakeSTT, FakeTTS, VoiceClient
from tests.b3_support import drop_user, make_user
from tests.b4_support import FakeChat, seed_catalog_committed, set_profile, unseed_catalog


@pytest.fixture(scope="module")
def catalog(migrated_dsn):
    st = seed_catalog_committed(migrated_dsn)
    yield
    unseed_catalog(migrated_dsn, st)


@pytest.fixture
def mk(migrated_dsn, monkeypatch, catalog, tmp_path):
    monkeypatch.setenv("BITEME_ENV", "test")
    get_settings.cache_clear()
    s = replace(get_settings(), inproc_worker=False, sse_poll_seconds=0.02, sse_max_seconds=10)

    def build(chat=None, **svc):
        from app.voice.acks import AckStore
        from app.voice.session import VoiceSettings
        tts = FakeTTS()
        services = {"chat": chat, "reco_critic": None, "docai": None, "image_store": None, "research_agent": None,
                    "ip_geo": None, "stt": FakeSTT(), "tts": tts, "translator": None,
                    "ack_store": AckStore(tts, None, cache_dir=str(tmp_path / "acks")),
                    "voice_settings": VoiceSettings(poll_s=0.01, speech_wait_s=10), **svc}
        rt = build_runtime(s, dsn=migrated_dsn, services=services)
        rt.runner.backoff_base = 0
        lim = rt.services.get("rate_limiter")
        if lim is not None:      # pin the clock mid-window: a minute boundary between requests would reset counts
            t = (int(time.time() // 3600) * 3600) + 1830.0
            lim.clock = lambda: t
        return TestClient(create_app(rt)), rt
    yield build
    get_settings.cache_clear()


def H(u, key=None):
    return {"X-Debug-User-Id": str(u), **({"Idempotency-Key": key} if key else {})}


def q(dsn, sql, *a):
    with psycopg.connect(dsn, row_factory=dict_row) as c:
        return c.execute(sql, a).fetchall()


# ---------------------------------------------------------------- rate limits
def test_assistant_route_is_limited_per_user_with_retry_after(mk, cuser, migrated_dsn, monkeypatch):
    monkeypatch.setenv("BITEME_RL_ASSISTANT", "2/60")
    client, rt = mk(FakeChat(default="ok"))
    codes = [client.post("/api/assistant/turn", json={"text": "hello there", "stream": False}, headers=H(cuser)).status_code
             for _ in range(2)]
    r = client.post("/api/assistant/turn", json={"text": "hello there", "stream": False}, headers=H(cuser))
    assert codes == [200, 200] and r.status_code == 429
    assert int(r.headers["retry-after"]) == 30                 # pinned clock: 30 s left in the 60 s window
    err = r.json()["error"]
    assert err["code"] == "rate_limited" and err["details"]["bucket"] == "assistant" and err["details"]["limit"] == 2
    other = make_user(migrated_dsn)                         # limits are per user
    try:
        assert client.post("/api/assistant/turn", json={"text": "hi", "stream": False},
                           headers=H(other)).status_code == 200
    finally:
        drop_user(migrated_dsn, other)
    rows = q(migrated_dsn, "select bucket, window_secs, count from public.rate_limit_counters where user_id = %s", cuser)
    assert rows == [{"bucket": "assistant", "window_secs": 60, "count": 3}]


def test_ai_actions_are_limited_but_cheap_actions_are_not(mk, cuser, migrated_dsn, monkeypatch):
    monkeypatch.setenv("BITEME_RL_AI_ACTION", "1/60")
    set_profile(migrated_dsn, cuser)
    client, rt = mk()
    assert client.post("/api/actions/resolve_nutrition", json={"dish": "idli"}, headers=H(cuser)).status_code == 200
    assert client.post("/api/actions/resolve_nutrition", json={"dish": "idli"}, headers=H(cuser)).status_code == 429
    assert client.post("/api/actions/recommend_meals", json={"context": "home"}, headers=H(cuser)).status_code == 429
    for _ in range(4):
        assert client.post("/api/actions/get_day", json={}, headers=H(cuser)).status_code == 200


def test_voice_session_and_turn_limits(mk, cuser, migrated_dsn, monkeypatch):
    monkeypatch.setenv("BITEME_RL_VOICE_SESSION", "1/60")
    monkeypatch.setenv("BITEME_RL_VOICE_TURN", "1/60")
    set_profile(migrated_dsn, cuser)
    client, rt = mk()
    with client.websocket_connect("/api/voice/stream", headers=H(cuser)) as ws:
        v = VoiceClient(ws, None)
        v.start(language="en-IN")
        first = v.type("what did I eat today")
        assert any(m.get("type") == "voice.trace" for m in first)
        ws.send_json({"type": "text", "text": "and yesterday"})
        err = v.until(lambda d: d.get("type") == "voice.error")[-1]
        assert err["data"]["code"] == "rate_limited" and err["data"]["retry_after_s"] >= 1
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect("/api/voice/stream", headers=H(cuser)) as ws:
            ws.receive()
    assert e.value.code == 4429


def test_rate_limiter_disabled_by_env(mk, cuser, migrated_dsn, monkeypatch):
    monkeypatch.setenv("BITEME_RL_AI_ACTION", "1/60")
    monkeypatch.setenv("BITEME_RATE_LIMIT_ENABLED", "0")
    client, rt = mk()
    for _ in range(3):
        assert client.post("/api/actions/resolve_nutrition", json={"dish": "dosa"}, headers=H(cuser)).status_code == 200


# ---------------------------------------------------------------- usage + structured logs
def test_assistant_turn_writes_usage_per_step_and_json_logs_with_ids(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    chat = FakeChat([[("get_day", {})], "All good."])
    client, rt = mk(chat)
    buf = io.StringIO()
    h = obs.configure_logging("json", "INFO", stream=buf)
    try:
        r = client.post("/api/assistant/turn", json={"text": "how is my day going overall"},
                        headers={**H(cuser), "X-Request-Id": "req-b9"})
        assert r.status_code == 200 and r.headers["x-request-id"] == "req-b9"
        tid = r.headers["X-Task-Id"]
        deadline = time.time() + 10
        while q(migrated_dsn, "select status from public.ai_tasks where id = %s", tid)[0]["status"] not in \
                ("succeeded", "partially_succeeded", "failed") and time.time() < deadline:
            time.sleep(0.05)
        assert rt.services["usage_sink"].flush(10)
    finally:
        import logging
        logging.getLogger().removeHandler(h)
    assert len(chat.calls) == 2
    rows = q(migrated_dsn, """select provider, operation, model, input_tokens, output_tokens, task_kind, step_no,
                                     step_name, tool, user_id from public.ai_usage where task_id = %s order by id""", tid)
    assert len(rows) == 2 and all(r["provider"] == "sarvam_chat" and r["task_kind"] == "assistant_turn" for r in rows)
    assert [r["input_tokens"] for r in rows] == [100, 100] and rows[1]["output_tokens"] == 20
    assert all(r["step_no"] and r["step_name"] and r["tool"] == r["step_name"] for r in rows)
    assert all(r["user_id"] == cuser for r in rows)
    lines = [json.loads(l) for l in buf.getvalue().splitlines() if l.startswith("{")]
    steps = [l for l in lines if l["msg"] == "step.finished" and l.get("task_id") == tid]
    assert steps and all(l["step_id"] == f"{tid}/{l['step_no']}" and "ms" in l["data"] for l in steps)
    assert not [l for l in lines if str(cuser) in json.dumps(l)]          # no user ids in logs
    with psycopg.connect(migrated_dsn, row_factory=dict_row) as c:
        by_tool = usage.summary(c, since_hours=1, group=("tool", "provider"))
        by_provider = usage.summary(c, since_hours=1, group=("provider",))
    assert {"model_1", "model_2"} <= {s["tool"] for s in by_tool if s["provider"] == "sarvam_chat"}
    assert any(s["provider"] == "sarvam_chat" and s["input_tokens"] >= 200 for s in by_provider)


# ---------------------------------------------------------------- retention
def test_retention_policy(factory, cuser, migrated_dsn):
    with psycopg.connect(migrated_dsn) as c:
        ids = {}
        ids["conv_old"] = c.execute("""insert into public.conversation_state (user_id, channel, expires_at)
                                       values (%s, 'text', now() - interval '3 hours') returning id""", (cuser,)).fetchone()[0]
        ids["conv_grace"] = c.execute("""insert into public.conversation_state (user_id, channel, expires_at)
                                         values (%s, 'voice', now() - interval '10 minutes') returning id""", (cuser,)).fetchone()[0]
        ids["conv_live"] = c.execute("""insert into public.conversation_state (user_id, channel)
                                        values (%s, 'text') returning id""", (cuser,)).fetchone()[0]
        c.execute("""insert into public.interaction_log (user_id, conversation_id, role, kind)
                     values (%s, %s, 'user', 'utterance')""", (cuser, ids["conv_old"]))

        def task(status, expires):
            return c.execute(f"""insert into public.ai_tasks (kind, user_id, status, expires_at)
                                 values ('assistant_turn', %s, %s, now() + interval '{expires}') returning id""",
                             (cuser, status)).fetchone()[0]
        ids["t_done"] = task("succeeded", "1 day")
        ids["t_running"] = task("running", "1 day")
        ids["t_waiting"] = task("waiting_user", "-9 days")
        for t in (ids["t_done"], ids["t_running"], ids["t_waiting"]):
            c.execute("""insert into public.ai_task_events (task_id, user_id, seq, type, created_at)
                         values (%s, %s, 1, 'task.started', now() - interval '8 days'),
                                (%s, %s, 2, 'step.started', now())""", (t, cuser, t, cuser))

        def session(origin, age_days):
            inp = Jsonb({"origin": origin} if origin else {})
            return c.execute(f"""insert into public.reco_sessions (user_id, kind, input, created_at)
                                 values (%s, 'home', %s, now() - interval '{age_days} days') returning id""",
                             (cuser, inp)).fetchone()[0]
        ids["s_picks_old"] = session("home_picks", 20)
        ids["s_picks_new"] = session("home_picks", 2)
        ids["s_picks_logged"] = session("home_picks", 20)
        ids["s_user_reco"] = session(None, 200)
        c.execute("""insert into public.meal_logs (user_id, local_date, slot, source, reco_session_id)
                     values (%s, current_date, 'lunch', 'reco', %s)""", (cuser, ids["s_picks_logged"]))
        c.execute("""insert into public.rate_limit_counters (user_id, bucket, window_secs, window_start, count)
                     values (%s, 'assistant', 60, now() - interval '3 days', 5), (%s, 'assistant', 60, now(), 1)""",
                  (cuser, cuser))
        c.execute("""insert into public.ai_usage (user_id, provider, operation, created_at)
                     values (%s, 'x', 'old', now() - interval '100 days'), (%s, 'x', 'new', now())""", (cuser, cuser))
    with factory() as c:
        out = retention.run(c)
    assert out["conversation_state"] >= 1 and out["abandoned_tasks"] >= 1 and out["task_events"] >= 2
    with psycopg.connect(migrated_dsn, row_factory=dict_row) as c:
        convs = {r["id"] for r in c.execute("select id from public.conversation_state where user_id = %s", (cuser,))}
        assert convs == {ids["conv_grace"], ids["conv_live"]}
        il = c.execute("select conversation_id from public.interaction_log where user_id = %s", (cuser,)).fetchone()
        assert il["conversation_id"] is None                              # episodic log kept, link cleared
        ev = {(r["task_id"], r["seq"]) for r in c.execute(
            "select task_id, seq from public.ai_task_events where user_id = %s", (cuser,))}
        assert (ids["t_running"], 1) in ev                                 # live task keeps its old events
        assert (ids["t_done"], 1) not in ev and (ids["t_done"], 2) in ev
        assert (ids["t_waiting"], 1) not in ev
        st = c.execute("select status from public.ai_tasks where id = %s", (ids["t_waiting"],)).fetchone()["status"]
        assert st == "cancelled"
        sess = {r["id"] for r in c.execute("select id from public.reco_sessions where user_id = %s", (cuser,))}
        assert ids["s_picks_old"] not in sess
        assert {ids["s_picks_new"], ids["s_picks_logged"], ids["s_user_reco"]} <= sess
        assert [r["count"] for r in c.execute(
            "select count from public.rate_limit_counters where user_id = %s", (cuser,))] == [1]
        assert [r["operation"] for r in c.execute(
            "select operation from public.ai_usage where user_id = %s", (cuser,))] == ["new"]


def test_dispatch_cycle_runs_retention_at_most_once_per_interval(factory, monkeypatch):
    from app.services.outbox.dispatcher import run_dispatch_cycle
    monkeypatch.setenv("BITEME_RETENTION_INTERVAL_MINUTES", "60")
    retention.reset_throttle()
    first = run_dispatch_cycle(factory, {})
    second = run_dispatch_cycle(factory, {})
    assert isinstance(first["retention"], dict) and "conversation_state" in first["retention"]
    assert second["retention"] is None
    monkeypatch.setenv("BITEME_RETENTION_ENABLED", "0")
    retention.reset_throttle()
    assert run_dispatch_cycle(factory, {})["retention"] is None


def test_home_picks_sessions_are_marked_for_retention(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    client, rt = mk()
    r = client.get("/api/home-picks?slot=lunch", headers=H(cuser)).json()
    for _ in range(5):
        if rt.runner.work_once(["precompute_picks"]) is None:
            break
    rows = q(migrated_dsn, "select input from public.reco_sessions where user_id = %s", cuser)
    assert rows and all(x["input"].get("origin") == "home_picks" for x in rows), (r, rows)


# ---------------------------------------------------------------- nightly evals
def test_nightly_records_every_suite_including_skips_and_errors(migrated_dsn, monkeypatch):
    from evals import nightly
    monkeypatch.delenv("BITEME_EVAL_AGENT_ID", raising=False)
    monkeypatch.setitem(nightly.RUNNERS, "voice", lambda dsn, a: (_ for _ in ()).throw(RuntimeError("boom")))
    with psycopg.connect(migrated_dsn) as c:
        c.execute("delete from public.eval_runs")
    out = nightly.run(migrated_dsn, ["reco_rules", "voice", "nutrition_accuracy", "resolve_coverage",
                                     "nutrition_accuracy_agent"], ["reco_rules"])
    try:
        s = out["suites"]
        assert s["reco_rules"]["status"] == "ran" and s["reco_rules"]["passed"] is True
        assert s["voice"]["status"] == "error" and s["voice"]["passed"] is False
        assert {s[k]["status"] for k in ("nutrition_accuracy", "resolve_coverage", "nutrition_accuracy_agent")} == {"skipped"}
        assert out["passed"] is True                                      # gate = reco_rules only
        rows = q(migrated_dsn, "select suite, passed, metrics, notes from public.eval_runs")
        by = {r["suite"]: r for r in rows}
        assert set(by) == {"reco_rules", "voice", "nutrition_accuracy", "resolve_coverage", "nutrition_accuracy_agent",
                           "nightly"}
        assert by["nutrition_accuracy"]["metrics"]["status"] == "skipped" and not by["nutrition_accuracy"]["passed"]
        assert by["voice"]["notes"].startswith("error") and by["nightly"]["passed"] is True
        out2 = nightly.run(migrated_dsn, ["voice"], ["voice"])            # a failing gate suite fails the job
        assert out2["passed"] is False
    finally:
        with psycopg.connect(migrated_dsn) as c:
            c.execute("delete from public.eval_runs")


def test_reco_rules_gate_returns_a_boolean(migrated_dsn):
    from evals.reco_rules import run
    res = run(migrated_dsn, record=False)
    assert res["passed"] is True and res["passed_cases"] == res["n"] == 60
