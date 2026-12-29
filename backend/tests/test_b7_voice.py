"""WS /api/voice/stream end to end (real DB + TestClient websocket; scripted STT/TTS/translator/chat fakes)."""
from dataclasses import replace

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app.api.v3.runtime import build_runtime
from app.api.v3.standalone import create_app
from app.core.settings_v3 import get_settings
from app.voice.acks import AckStore
from app.voice.session import VoiceSettings
from tests.b4_support import FakeChat, seed_catalog_committed, set_profile, unseed_catalog
from tests.b7_support import (FakeSTT, FakeTranslator, FakeTTS, SlowChat, VoiceClient, cards, of, spoken,
                              trace)

pytestmark = pytest.mark.timeout(90)


@pytest.fixture(scope="module")
def catalog(migrated_dsn):
    st = seed_catalog_committed(migrated_dsn)
    yield
    unseed_catalog(migrated_dsn, st)


@pytest.fixture
def mk(migrated_dsn, monkeypatch, catalog, tmp_path):
    monkeypatch.setenv("BITEME_ENV", "test")
    get_settings.cache_clear()
    s = replace(get_settings(), inproc_worker=False, sse_poll_seconds=0.02, sse_max_seconds=20)

    def build(chat=None, *, stt=None, tts=None, translator=None, ack_after_ms=5000, **svc):
        stt = stt if stt is not None else FakeSTT()
        tts = tts if tts is not None else FakeTTS()
        services = {"chat": chat, "reco_critic": None, "stt": stt, "tts": tts, "translator": translator,
                    "ack_store": AckStore(tts, translator, cache_dir=str(tmp_path / "acks")),
                    "voice_settings": VoiceSettings(ack_after_ms=ack_after_ms, poll_s=0.01, speech_wait_s=10),
                    **svc}
        rt = build_runtime(s, dsn=migrated_dsn, services=services)
        rt.runner.backoff_base = 0
        return TestClient(create_app(rt)), rt, stt, tts
    yield build
    get_settings.cache_clear()


def connect(client, user, stt):
    return client.websocket_connect("/api/voice/stream", headers={"X-Debug-User-Id": str(user)})


def q(dsn, sql, *a):
    with psycopg.connect(dsn, row_factory=dict_row) as c:
        return c.execute(sql, a).fetchall()


def test_recommend_choose_log_undo_fully_by_voice(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    client, rt, stt, tts = mk(FakeChat())
    with connect(client, cuser, stt) as ws:
        v = VoiceClient(ws, stt)
        ready = v.start()
        assert ready["data"]["stt"] and ready["data"]["tts"] and ready["data"]["language"] == "en-IN"

        # 1. recommend
        m1 = v.say("what should I eat for dinner", conf=0.95)
        assert of(m1, "caption.partial") and of(m1, "caption.final")[0]["data"]["text"] == "what should I eat for dinner"
        reco = cards(m1, "reco_list")[0]
        assert len(reco["items"]) >= 2
        assert "top pick" in spoken(m1).lower() and "second one" in spoken(m1).lower()
        assert any("bytes" in m for m in m1)                                        # audio frames were sent
        t1 = trace(m1)
        assert t1["intent"] == "recommend_home" and t1["speech_end_to_first_audio_ms"] is not None

        # 2. choose by referent
        m2 = v.say("I'll have the second one", conf=0.95)
        second = reco["items"][1]
        assert of(m2, "ui.highlight")[0]["data"]["target_id"] == second["reco_item_id"]
        assert cards(m2, "undo") and second["title"] in spoken(m2) and "undo" in spoken(m2).lower()
        assert trace(m2)["tool"] == "choose_dish" and trace(m2)["route_source"] == "referent"

        # 3. log it → draft (not a log yet)
        m3 = v.say("log it", conf=0.95)
        draft = cards(m3, "log_draft")[0]
        assert "save it" in spoken(m3).lower()
        assert not q(migrated_dsn, "select 1 from public.meal_logs where user_id = %s", cuser)   # pick ≠ log

        # 4. yes → confirm_log
        m4 = v.say("yes save it", conf=0.95)
        assert cards(m4, "undo") and "logged" in spoken(m4).lower()
        meal = q(migrated_dsn, "select id, source, deleted_at from public.meal_logs where user_id = %s", cuser)
        assert len(meal) == 1 and meal[0]["source"] == "voice" and meal[0]["deleted_at"] is None

        # 5. undo that
        m5 = v.say("undo that", conf=0.95)
        assert "undone" in spoken(m5).lower()
    meal = q(migrated_dsn, "select deleted_at from public.meal_logs where user_id = %s", cuser)
    assert meal[0]["deleted_at"] is not None
    acts = q(migrated_dsn, "select action, channel, undone_at from public.action_log where user_id = %s order by created_at",
             cuser)
    assert [(a["action"], a["channel"]) for a in acts] == [("choose_dish", "voice"), ("confirm_log", "voice"),
                                                           ("undo", "voice")]
    assert acts[1]["undone_at"] is not None
    assert draft["draft_id"]
    assert {c["language"] for c in tts.calls} == {"en-IN"} and {c["speaker"] for c in tts.calls} == {"simran_en_customer"}


def test_barge_in_cancels_speech_and_generation_keeps_task_then_new_turn(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    chat = SlowChat(n=40, delay=0.05)
    client, rt, stt, tts = mk(chat, tts=FakeTTS(chunk_delay_s=0.2, chunks=5))
    with connect(client, cuser, stt) as ws:
        v = VoiceClient(ws, stt)
        v.start()
        ws.send_json({"type": "text", "text": "tell me something interesting about protein"})
        v.until(lambda d: d.get("type") == "tts.start")
        ws.send_json({"type": "barge_in"})
        msgs = v.turn()
        ends = of(msgs, "tts.end")
        assert ends and ends[0]["data"]["interrupted"] is True
        tr = trace(msgs)
        assert tr["interrupted"] and "barge_in:client" in tr["notes"]
        tid = tr["task_id"]
        # the next turn works normally
        m2 = v.say("undo that", conf=0.95)
        assert trace(m2)["intent"] == "undo"
    row = q(migrated_dsn, "select status, result from public.ai_tasks where id = %s", tid)[0]
    assert row["status"] == "succeeded" and row["result"]["interrupted"] is True       # task state kept
    assert chat.sent < 40                                                              # generation stopped early
    assert q(migrated_dsn, "select 1 from public.interaction_log where task_id = %s and kind = 'barge_in'", tid)


def test_new_partial_while_speaking_is_an_automatic_barge_in(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    client, rt, stt, tts = mk(FakeChat(), tts=FakeTTS(chunk_delay_s=0.3, chunks=6))
    with connect(client, cuser, stt) as ws:
        v = VoiceClient(ws, stt)
        v.start()
        stt.script.append(("what should I eat for dinner", "en-IN", 0.95))
        from tests.b7_support import loud_frame
        ws.send_bytes(loud_frame()); ws.send_json({"type": "end_of_speech"})
        v.until(lambda d: d.get("type") == "tts.start")
        stt.script.append(("how much protein is left", "en-IN", 0.95))   # user talks over the reply
        ws.send_bytes(loud_frame()); ws.send_json({"type": "end_of_speech"})
        v.until(lambda d: d.get("type") == "voice.trace" and d["data"]["intent"] == "get_day")
        traces = [t["data"] for t in of(v.log, "voice.trace")]
        assert any(e["data"]["interrupted"] for e in of(v.log, "tts.end"))
        first = next(t for t in traces if t["intent"] == "recommend_home")
        assert "barge_in:auto" in first["notes"]


def test_low_stt_confidence_reads_back_and_asks_one_question(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    client, rt, stt, tts = mk(FakeChat())
    with connect(client, cuser, stt) as ws:
        v = VoiceClient(ws, stt)
        v.start()
        m1 = v.say("I had 2 idli for breakfast", conf=0.4)
        assert "I heard “I had 2 idli for breakfast”" in spoken(m1) and not cards(m1, "log_draft")
        assert "clarify:stt" in trace(m1)["notes"]
        m2 = v.say("yes", conf=0.9)
        assert cards(m2, "log_draft") and trace(m2)["tool"] == "draft_log"
        # a write heard with medium confidence is read back too; "no" asks again
        m3 = v.say("yes save it", conf=0.7)
        assert "did i get that right" in spoken(m3).lower()
        m4 = v.say("no", conf=0.95)
        assert "say it again" in spoken(m4).lower()
    assert not q(migrated_dsn, "select 1 from public.meal_logs where user_id = %s", cuser)


def test_hindi_and_tamil_turns_route_via_translation_and_reply_in_language(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    tr = FakeTranslator({"आज कितनी कैलोरी बची है": "how many calories are left today",
                         "இன்று இரவு என்ன சாப்பிடலாம்": "what should I eat for dinner tonight"})
    client, rt, stt, tts = mk(FakeChat(), translator=tr)
    with connect(client, cuser, stt) as ws:
        v = VoiceClient(ws, stt)
        v.start(language="auto")
        m1 = v.say("आज कितनी कैलोरी बची है", lang="hi-IN", conf=0.9)
        t1 = trace(m1)
        assert t1["language"] == "hi-IN" and t1["intent"] == "get_day"
        assert spoken(m1).startswith("[hi-IN] ")                                   # reply translated
        assert tts.calls[-1]["language"] == "hi-IN" and tts.calls[-1]["speaker"] == "aparna_hi_customer"
        m2 = v.type("இன்று இரவு என்ன சாப்பிடலாம்")                                    # typed: script → Tamil
        t2 = trace(m2)
        assert t2["language"] == "ta-IN" and t2["intent"] == "recommend_home"
        reco = cards(m2, "reco_list")[0]
        it = next(i for i in reco["items"] if i.get("reasons"))
        assert it["reasons"][0].startswith("[ta-IN] ") and reco["original_text"]   # card text via Translate
        assert not it["title"].startswith("[")                                     # dish names untouched
        assert t2["final_to_first_audio_ms"] is not None                            # Tamil is spoken too
        assert tts.calls[-1]["language"] == "ta-IN" and tts.calls[-1]["speaker"] == "simran_en_customer"  # any persona speaks any language
    utt = q(migrated_dsn, """select content from public.interaction_log where user_id = %s and kind = 'utterance'
                             order by id""", cuser)
    assert utt[0]["content"]["language"] == "hi-IN" and utt[0]["content"]["text_en"] == "how many calories are left today"


def test_confirm_write_asks_for_yes_and_runs_once(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    chat = FakeChat([[("delete_history", {})], "Deleted.", [("delete_history", {})]])
    client, rt, stt, tts = mk(chat)
    with connect(client, cuser, stt) as ws:
        v = VoiceClient(ws, stt)
        v.start()
        m1 = v.say("delete all my meal history", conf=0.95)
        assert of(m1, "waiting_user") and "say “yes” to confirm" in spoken(m1).lower()
        tid = trace(m1)["task_id"]
        m2 = v.say("yes", conf=0.95)
        assert trace(m2)["task_id"] == tid and of(m2, "task.finished")              # same task resumed
        m3 = v.say("delete my history", conf=0.95)
        m4 = v.say("no", conf=0.95)
        assert "won't" in spoken(m4).lower()
        tid3 = trace(m3)["task_id"]
    acts = q(migrated_dsn, "select action, channel from public.action_log where user_id = %s and action = 'delete_history'",
             cuser)
    assert acts == [{"action": "delete_history", "channel": "voice"}]
    assert q(migrated_dsn, "select status from public.ai_tasks where id = %s", tid3)[0]["status"] == "cancelled"


def test_make_it_half_and_actually_lunch_rewrite_the_open_draft(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    client, rt, stt, tts = mk(FakeChat())
    with connect(client, cuser, stt) as ws:
        v = VoiceClient(ws, stt)
        v.start()
        d1 = cards(v.say("I had 2 chapati and dal for dinner", conf=0.95), "log_draft")[0]
        d2 = cards(v.say("make it half", conf=0.95), "log_draft")[0]
        d3 = cards(v.say("actually lunch, not dinner", conf=0.95), "log_draft")[0]
        m = v.say("yes", conf=0.95)
        assert "logged" in spoken(m).lower()
    k1 = sum(i["nutrition"]["kcal"] for i in d1["items"])
    k2 = sum(i["nutrition"]["kcal"] for i in d2["items"])
    assert d1["slot"] == "dinner" and d2["slot"] == "dinner" and d3["slot"] == "lunch"
    assert abs(k2 / k1 - 0.5) < 0.02, (k1, k2)                                     # recomputed, not guessed
    assert [i["name"] for i in d1["items"]] == ["chapati", "dal"] == [i["name"] for i in d2["items"]]
    assert "1 piece" in (d2["items"][0]["nutrition"].get("portion") or "")         # 2 chapati → 1 chapati
    meal = q(migrated_dsn, "select slot from public.meal_logs where user_id = %s", cuser)
    assert meal == [{"slot": "lunch"}]


def test_pre_rendered_ack_plays_when_the_reply_is_slow(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    client, rt, stt, tts = mk(SlowChat(n=3, delay=0.4), ack_after_ms=100)
    with connect(client, cuser, stt) as ws:
        v = VoiceClient(ws, stt)
        v.start()
        import time
        time.sleep(0.3)                                                    # session start warmed the clips
        m = v.say("tell me about protein in dal", conf=0.95)
        starts = of(m, "tts.start")
        assert starts[0]["data"]["kind"] == "ack" and starts[0]["data"]["audio_clip_id"]
        assert trace(m)["ack_played"] is True
        cid = starts[0]["data"]["audio_clip_id"]
        ack_ev = of(m, "ack")[0]["data"]
        assert ack_ev["audio_clip_id"] == cid and ack_ev["text"] == "Sure, one sec."
    r = client.get(f"/api/voice/acks/{cid}", headers={"X-Debug-User-Id": str(cuser)})
    assert r.status_code == 200 and r.content.startswith(b"RIFF")
    assert client.get("/api/voice/acks/nope", headers={"X-Debug-User-Id": str(cuser)}).status_code == 404


def test_auth_required_and_degraded_without_stt(mk, cuser, migrated_dsn):
    set_profile(migrated_dsn, cuser)
    client, rt, stt, tts = mk(FakeChat())
    rt.services["stt"] = None
    with pytest.raises(Exception):
        with client.websocket_connect("/api/voice/stream") as ws:
            ws.receive_json()
    with connect(client, cuser, None) as ws:
        v = VoiceClient(ws, None)
        assert v.start()["data"]["stt"] is False
        from tests.b7_support import loud_frame
        ws.send_bytes(loud_frame())
        err = v.until(lambda d: d.get("type") == "voice.error")[-1]
        assert err["data"]["code"] == "stt_unavailable"
        m = v.type("how much protein is left")                              # typed turns still work
        assert trace(m)["intent"] == "get_day"
