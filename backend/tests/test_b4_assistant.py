"""POST /api/assistant/turn end to end (real DB, TestClient, in-thread turn runner, scripted fake model)."""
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
from tests.b4_support import FakeChat, provider_down, seed_catalog_committed, set_profile, unseed_catalog


@pytest.fixture(scope="module")
def catalog(migrated_dsn):
    st = seed_catalog_committed(migrated_dsn)
    yield
    unseed_catalog(migrated_dsn, st)


@pytest.fixture
def mk(migrated_dsn, monkeypatch, catalog):
    monkeypatch.setenv("BITEME_ENV", "test")
    get_settings.cache_clear()
    s = replace(get_settings(), inproc_worker=False, sse_poll_seconds=0.02, sse_max_seconds=20)

    def build(chat=None, **svc):
        rt = build_runtime(s, dsn=migrated_dsn, services={"chat": chat, "reco_critic": None, **svc})
        rt.runner.backoff_base = 0
        return TestClient(create_app(rt)), rt
    yield build
    get_settings.cache_clear()


def H(u, key=None):
    h = {"X-Debug-User-Id": str(u)}
    if key:
        h["Idempotency-Key"] = key
    return h


def sse(text):
    out = []
    for block in text.split("\n\n"):
        d = dict(l.split(": ", 1) for l in block.splitlines() if l and not l.startswith(":") and ": " in l)
        if "data" in d:
            out.append({"id": int(d["id"]), "event": d["event"], "data": json.loads(d["data"])["data"]})
    return out


def turn(client, user, text, conv=None, key=None):
    body = {"text": text}
    if conv:
        body["conversation_id"] = conv
    r = client.post("/api/assistant/turn", json=body, headers=H(user, key))
    assert r.status_code == 200, r.text
    return r.headers["X-Task-Id"], r.headers["X-Conversation-Id"], sse(r.text)


def task(dsn, tid):
    with psycopg.connect(dsn, row_factory=dict_row) as c:
        return c.execute("select * from public.ai_tasks where id = %s", (tid,)).fetchone()


def types(evs):
    return [e["event"] for e in evs]


def test_fast_path_teriyaki_acceptance(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    chat = FakeChat()
    client, rt = mk(chat)
    tid, conv, evs = turn(client, cuser, "I want teriyaki noodles for dinner")
    t = types(evs)
    assert t[:2] == ["task.started", "ack"] and t[-1] == "task.finished"
    assert t.index("tool.started") < t.index("tool.finished") < t.index("card") < t.index("text.delta")
    card = next(e["data"]["card"] for e in evs if e["event"] == "card" and e["data"]["card"]["card"] == "reco_list")
    assert card["items"][0]["is_anchor"] and card["items"][0]["title"].lower().startswith("teriyaki noodles")
    assert "noodle" in card["items"][1]["title"].lower() or "ramen" in card["items"][1]["title"].lower()
    assert chat.calls == []                                            # fast path: no model round trip
    row = task(migrated_dsn, tid)
    assert row["status"] == "succeeded" and "teriyaki" in row["result"]["text"].lower()
    with psycopg.connect(migrated_dsn, row_factory=dict_row) as c:
        roles = [r["role"] for r in c.execute("select role from public.interaction_log where task_id = %s order by id",
                                              (tid,)).fetchall()]
        w = c.execute("select working from public.conversation_state where id = %s", (conv,)).fetchone()["working"]
    assert roles == ["user", "tool", "assistant"]
    assert w["last_reco"]["session_id"] == card["session_id"]


def test_dinner_question_gives_tiered_combos(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    client, _ = mk(FakeChat())
    _, _, evs = turn(client, cuser, "what should I eat for dinner")
    card = next(e["data"]["card"] for e in evs if e["event"] == "card")
    order = {"best": 0, "better": 1, "good": 2}
    assert [order[i["tier"]] for i in card["items"]] == sorted(order[i["tier"]] for i in card["items"])
    assert all({c["role"] for c in i["components"]} & {"main", "carb_base"} for i in card["items"])


def test_orchestrated_parallel_tools_streamed_reply_and_trace(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    chat = FakeChat([[("get_day", {}), ("resolve_nutrition", {"dish": "idli"})], "Yes — idli fits nicely today."])
    client, _ = mk(chat)
    tid, _, evs = turn(client, cuser, "is idli a good idea for me right now honestly")
    assert len(chat.calls) == 2 and chat.calls[0]["model"] == "sarvam-105b-conversations"
    tool_msgs = [m for m in chat.calls[1]["messages"] if m["role"] == "tool"]
    assert {m["tool_call_id"] for m in tool_msgs} == {"c1_0", "c1_1"}
    assert "recommend_meals" in chat.calls[0]["tools"] and "lookup_indb" not in chat.calls[0]["tools"]
    t = types(evs)
    assert t.count("tool.started") == 2 and t.count("tool.finished") == 2
    deltas = "".join(e["data"]["text"] for e in evs if e["event"] == "text.delta")
    assert deltas == "Yes — idli fits nicely today."
    res = task(migrated_dsn, tid)["result"]
    assert res["text"] == "Yes — idli fits nicely today."
    assert [x["step"] for x in res["trace"] if "step" in x] == ["model_1", "model_2"]
    assert {x["tool"] for x in res["trace"] if "tool" in x} == {"get_day", "resolve_nutrition"}


def test_working_memory_reaches_the_model_next_turn(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    chat = FakeChat(["Sure — the second one is a lighter choice."])
    client, _ = mk(chat)
    _, conv, evs = turn(client, cuser, "what should I eat for dinner")
    sid = next(e["data"]["card"]["session_id"] for e in evs if e["event"] == "card")
    turn(client, cuser, "hmm tell me more about the second one", conv=conv)
    sys_msg = chat.calls[0]["messages"][0]["content"]
    assert sid in sys_msg
    history = [m for m in chat.calls[0]["messages"] if m["role"] in ("user", "assistant")]
    assert history[0]["content"] == "what should I eat for dinner" and "cards shown: reco_list" in history[1]["content"]


def test_confirm_write_parks_then_resume_executes_once_without_new_model_calls(mk, cuser, migrated_dsn):
    chat = FakeChat([[("delete_history", {})], "Your history is deleted."])
    client, rt = mk(chat)
    tid, _, evs = turn(client, cuser, "please wipe all my food history")
    assert evs[-1]["event"] == "waiting_user"
    card = evs[-1]["data"]["card"]
    assert card["card"] == "confirm" and card["action"] == "delete_history" and card["task_id"] == tid
    with psycopg.connect(migrated_dsn) as c:
        assert c.execute("select count(*) from public.action_log where user_id = %s and action = 'delete_history'",
                         (cuser,)).fetchone()[0] == 0
    assert client.post(f"/api/tasks/{tid}/resume", json={"input": {"confirmed": True}}, headers=H(cuser)).status_code == 200
    rt.runner.work_once(["assistant_turn"])
    row = task(migrated_dsn, tid)
    assert row["status"] == "succeeded" and row["result"]["text"] == "Your history is deleted."
    assert len(chat.calls) == 2                                          # model_1 was not re-run
    with psycopg.connect(migrated_dsn) as c:
        assert c.execute("select count(*) from public.action_log where user_id = %s and action = 'delete_history'",
                         (cuser,)).fetchone()[0] == 1


def test_crash_in_tools_step_retries_without_recalling_model(mk, cuser, migrated_dsn, monkeypatch):
    from app.assistant import orchestrator
    from app.tasks.runner import RetryableStepError
    chat = FakeChat([[("get_day", {})], "All good."])
    client, rt = mk(chat)
    real, n = orchestrator.run_calls, {"x": 0}

    def flaky(ctx, calls, confirmed):
        n["x"] += 1
        if n["x"] == 1:
            raise RetryableStepError("worker crashed mid-step")
        return real(ctx, calls, confirmed)
    monkeypatch.setattr(orchestrator, "run_calls", flaky)
    r = client.post("/api/assistant/turn", json={"text": "how is my day going overall", "stream": False}, headers=H(cuser))
    tid = r.json()["task_id"]
    for _ in range(100):
        if task(migrated_dsn, tid)["status"] == "queued" and task(migrated_dsn, tid)["attempts"] >= 1:
            break
        time.sleep(0.05)
    while task(migrated_dsn, tid)["status"] not in ("succeeded", "failed"):
        rt.runner.work_once(["assistant_turn"])
        time.sleep(0.05)
    row = task(migrated_dsn, tid)
    assert row["status"] == "succeeded" and row["result"]["text"] == "All good."
    assert len(chat.calls) == 2 and n["x"] == 2


def test_max_six_model_steps_then_partial_and_clarify(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    chat = FakeChat(default=[("get_day", {})])
    client, _ = mk(chat)
    tid, _, _ = turn(client, cuser, "keep checking my day forever please")
    res = task(migrated_dsn, tid)["result"]
    assert len(chat.calls) == 6 and res["partial"] and res["text"].endswith("which part matters most?")


def test_no_model_or_provider_down_degrades_gracefully(mk, cuser, migrated_dsn):
    client, _ = mk(None)
    tid, _, evs = turn(client, cuser, "something the router cannot parse at all")
    assert task(migrated_dsn, tid)["result"]["degraded"] and evs[-1]["event"] == "task.finished"
    chat = FakeChat([provider_down()])
    client, _ = mk(chat)
    tid, _, _ = turn(client, cuser, "another unparseable thing")
    assert task(migrated_dsn, tid)["status"] == "succeeded" and task(migrated_dsn, tid)["result"]["degraded"]


def test_same_idempotency_key_same_task(mk, cuser, migrated_dsn):
    client, _ = mk(FakeChat())
    t1, _, e1 = turn(client, cuser, "open camera", key="turn-1")
    t2, _, e2 = turn(client, cuser, "open camera", key="turn-1")
    assert t1 == t2 and types(e1) == types(e2) and types(e1).count("ack") == 1
    assert any(e["event"] == "ui.navigate" and e["data"]["screen"] == "camera" for e in e1)


def test_draft_then_yes_save_it_logs_with_undo(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    client, _ = mk(FakeChat())
    _, conv, evs = turn(client, cuser, "I had 2 idli for breakfast")
    draft = next(e["data"]["card"] for e in evs if e["event"] == "card")
    assert draft["card"] == "log_draft"
    _, _, evs2 = turn(client, cuser, "yes save it", conv=conv)
    cards = [e["data"]["card"]["card"] for e in evs2 if e["event"] == "card"]
    assert "undo" in cards
    with psycopg.connect(migrated_dsn) as c:
        assert c.execute("select count(*) from public.meal_logs where user_id = %s and source = 'assistant'",
                         (cuser,)).fetchone()[0] == 1
        w = c.execute("select working from public.conversation_state where id = %s", (conv,)).fetchone()[0]
    assert "open_draft_id" not in w and w.get("last_meal_id")


def test_context_compaction_writes_summary(mk, cuser, migrated_dsn):
    from app.db.repos.memory import MemoryRepo
    with psycopg.connect(migrated_dsn, row_factory=dict_row) as c:
        conv = MemoryRepo(c).get_or_create_conversation(cuser, "text")
        for i in range(24):
            MemoryRepo(c).log_interaction(cuser, "user" if i % 2 == 0 else "assistant",
                                          "utterance" if i % 2 == 0 else "reply", {"text": f"turn {i} " + "x" * 700},
                                          conversation_id=conv["id"])
        c.commit()
    chat = FakeChat(["User asked many long questions about dinner.", "Got it."])
    client, _ = mk(chat)
    turn(client, cuser, "remind me what we talked about", conv=str(conv["id"]))
    assert chat.calls[0]["model"] == "sarvam-105b"                     # compaction call (planner model)
    with psycopg.connect(migrated_dsn, row_factory=dict_row) as c:
        row = c.execute("select summary, working from public.conversation_state where id = %s", (conv["id"],)).fetchone()
    assert row["summary"] == "User asked many long questions about dinner." and row["working"]["compacted_upto"]
    assert "User asked many long questions" in chat.calls[1]["messages"][0]["content"]
    assert len([m for m in chat.calls[1]["messages"] if m["role"] in ("user", "assistant")]) <= 9


def test_recommend_meals_respond_async_progressive_envelope(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    client, rt = mk(FakeChat())
    r = client.post("/api/actions/recommend_meals", json={"context": "home", "slot": "dinner"},
                    headers={**H(cuser), "Prefer": "respond-async"})
    assert r.status_code == 200
    tid = r.json()["result"]["task_id"]
    rt.runner.work_once(["home_reco"])
    evs = sse(client.get(f"/api/tasks/{tid}/events", headers=H(cuser)).text)
    t = types(evs)
    assert "ack" in t and t[-1] == "task.finished"
    provisional = [e for e in evs if e["event"] == "card" and e["data"].get("provisional")]
    final = [e for e in evs if e["event"] == "card" and e["data"]["card"]["card"] == "reco_list"]
    assert provisional and all(e["data"]["card"]["reco_item_id"] is None for e in provisional)
    assert final and all(i["reco_item_id"] for i in final[0]["data"]["card"]["items"])
