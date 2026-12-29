import os
"""B7 offline checks (no DB): language, referents, yes/no, sentence chunking, voices, voice wording, provider
adapters against a local fake Sarvam WebSocket server / mocked HTTP, ack store."""
import asyncio
import base64
import json

import httpx
import pytest

from app.assistant import prompts
from app.providers.sarvam_stt import SarvamRealtimeSTT, normalize_event
from app.providers.sarvam_text import SarvamText
from app.providers.sarvam_tts import SarvamStreamingTTS
from app.voice import lang as L
from app.voice import referents as R
from app.voice.acks import AckStore, clip_id
from app.voice.speech import SentenceChunker
from app.voice.voices import speaker_for

pytestmark = pytest.mark.timeout(30)
W = {"last_reco": {"session_id": "s", "items": [{"rank": i + 1, "title": t, "reco_item_id": f"r{i + 1}"}
                                                 for i, t in enumerate(["Dal + Rice", "Paneer tikka + Roti", "Idli"])]},
     "last_choice": {"title": "Paneer tikka + Roti"}, "open_draft_id": "d"}
DRAFT = {"parts": [{"dish": "chapati", "portion": "2 piece"}, {"dish": "dal", "portion": None}],
         "slot": "dinner", "local_date": "2026-12-29", "text": "2 chapati and dal"}


def test_language_detection_order():
    assert L.detect("anything", stt_language="ta-IN")[0] == "ta-IN"
    assert L.detect("आज कितनी कैलोरी")[0] == "hi-IN" and L.detect("ಎರಡು ದೋಸೆ")[0] == "kn-IN"
    assert L.detect("log 2 idli")[0] == "en-IN"

    class Lid:
        def identify(self, t):
            return "hi-IN", "Latn"
    assert L.detect("mujhe kya khana chahiye", translator=Lid()) == ("hi-IN", "lid")     # romanised Hindi
    assert L.normalize("or") == "od-IN" and L.normalize("auto") is None and L.normalize("xx") is None


@pytest.mark.parametrize("text,tool,args", [
    ("I'll have the second one", "choose_dish", {"session_id": "s", "reco_item_id": "r2"}),
    ("number three", "choose_dish", {"session_id": "s", "reco_item_id": "r3"}),
    ("let's go with the last one", "choose_dish", {"session_id": "s", "reco_item_id": "r3"}),
    ("log it", "draft_log", {"text": "Paneer tikka, Roti"}),
    ("log the first one for lunch", "draft_log", {"text": "Dal, Rice", "slot": "lunch"}),
    ("make it half", "draft_log", {"text": "1 piece chapati, 0.5 serving dal", "slot": "dinner",
                                   "local_date": "2026-12-29"}),
    ("double it", "draft_log", {"text": "4 piece chapati, 2 serving dal", "slot": "dinner", "local_date": "2026-12-29"}),
    ("actually lunch, not dinner", "draft_log", {"text": "2 chapati and dal", "slot": "lunch",
                                                 "local_date": "2026-12-29"}),
])
def test_referents(text, tool, args):
    route, extras = R.resolve(text, W, lambda d: DRAFT)
    assert route.fast and route.tool == tool and route.args == args
    if tool == "choose_dish":
        assert extras["highlight"] == args["reco_item_id"]


def test_referents_need_context():
    assert R.resolve("the second one", {}) is None                     # nothing shown yet → router decides
    assert R.resolve("log it", {"last_reco": W["last_reco"]}) is None   # nothing chosen
    assert R.resolve("make it half", {"last_reco": W["last_reco"]}, lambda d: DRAFT) is None   # no open draft
    assert R.resolve("what should I eat for dinner", W, lambda d: DRAFT) is None


def test_yes_no_multilingual():
    for y in ("yes", "Yes, please", "haan", "हाँ", "ஆம்", "ಹೌದು", "yes delete it", "ok go ahead"):
        assert R.yes_no(y) == "yes", y
    for n in ("no", "no thanks", "nahi", "नहीं", "இல்லை", "ಇಲ್ಲ", "cancel"):
        assert R.yes_no(n) == "no", n
    assert R.yes_no("what about dinner") is None


def test_chunker_first_chunk_early_and_decimals_intact():
    c = SentenceChunker()
    out = []
    for d in ["Your best pick is dal, rice and salad, around 4", "50 kcal and 2.5 g fibre. ", "**Next** is idli!"]:
        out += c.feed(d)
    out += c.flush()
    assert out[0] == "Your best pick is dal, rice and salad,"
    assert out[1] == "around 450 kcal and 2.5 g fibre." and out[2] == "Next is idli!"
    long = SentenceChunker().feed("word " * 120 + ".")
    assert all(len(x) <= 241 for x in long)


def test_voices():
    assert speaker_for("en-IN", "simran_en_customer") == ("bulbul:v4-flash", "simran_en_customer")
    assert speaker_for("hi-IN", "simran_en_customer") == ("bulbul:v4-flash", "aparna_hi_customer")
    # any persona can speak any language → nothing is left silent
    assert speaker_for("ta-IN") == ("bulbul:v4-flash", "simran_en_customer")
    assert speaker_for("kn-IN", "aparna_hi_customer") == ("bulbul:v4-flash", "aparna_hi_customer")
    assert speaker_for("ml-IN")[1] == "sreejith_ml_customer" and speaker_for("od-IN")[1] == "ipsita_or_customer"
    assert speaker_for("od-IN", "ipsita_or_customer")[1] == "ipsita_or_customer"
    os.environ["BITEME_TTS_SPEAKERS"] = '{"ta-IN": "x_ta_customer"}'
    try:
        assert speaker_for("ta-IN", "simran_en_customer")[1] == "x_ta_customer"   # native beats the off-language pick
        assert speaker_for("ta-IN", "y_ta_calm")[1] == "y_ta_calm"                 # the user's own Tamil pick wins
    finally:
        del os.environ["BITEME_TTS_SPEAKERS"]


def test_voice_wording_reads_numbers_from_tools_only():
    t = prompts.voice_reply("draft_log", True, {"status": "succeeded", "card": {"items": [
        {"name": "idli", "nutrition": {"kcal": 116.4}}, {"name": "sambar", "nutrition": {"kcal": 90}}]}})
    assert t == "I've drafted idli, sambar, about 206 kcal. Shall I save it?"
    assert prompts.voice_reply("confirm_log", True, {"items": ["idli"]}).endswith("Say “undo” to take it back.")
    nc = prompts.voice_reply("delete_history", False, None, None, {"prompt": "Delete all history?"})
    assert nc == "Delete all history? Say “yes” to confirm or “no” to cancel."
    assert "Reply in Tamil" in prompts.channel_rules("voice", "ta-IN")


def test_stt_event_normalisation():
    p = normalize_event({"type": "transcript.partial", "data": {"transcript": "what sh", "language_code": "en-IN"}})
    f = normalize_event({"type": "transcript.final", "data": {"transcript": " what should I eat ", "confidence": "0.8"}})
    e = normalize_event({"type": "error", "data": {"message": "x", "is_fatal": True}})
    assert (p.kind, p.text) == ("partial", "what sh") and (f.kind, f.text, f.confidence) == ("final", "what should I eat", 0.8)
    assert e.kind == "error" and e.fatal


def test_translate_and_lid_request_shapes():
    seen = []

    def h(req):
        seen.append((req.url.path, json.loads(req.content), req.headers.get("api-subscription-key")))
        if req.url.path == "/translate":
            return httpx.Response(200, json={"translated_text": "नमस्ते", "source_language_code": "en-IN"})
        return httpx.Response(200, json={"language_code": "ta-IN", "script_code": "Taml"})
    t = SarvamText(api_key="k", base="https://api.test")
    t.http = httpx.Client(transport=httpx.MockTransport(h), headers={"api-subscription-key": "k"})
    assert t.translate("Hello", "en-IN", "hi-IN") == "नमस्ते" and t.translate("Hello", "en-IN", "hi-IN") == "नमस्ते"
    assert t.identify("வணக்கம்") == ("ta-IN", "Taml")
    assert seen[0] == ("/translate", {"input": "Hello", "source_language_code": "en-IN", "target_language_code": "hi-IN",
                                      "numerals_format": "international"}, "k")
    assert len(seen) == 2 and seen[1][0] == "/text-lid"                     # second translate came from cache


async def _fake_sarvam(handler):
    import websockets
    srv = await websockets.serve(handler, "127.0.0.1", 0)
    port = srv.sockets[0].getsockname()[1]
    return srv, f"ws://127.0.0.1:{port}"


def test_stt_adapter_speaks_documented_protocol():
    got = {}

    async def handler(ws):
        req = getattr(ws, "request", None)
        got["path"] = req.path if req else ws.path
        got["key"] = (req.headers if req else ws.request_headers).get("api-subscription-key")
        m = json.loads(await ws.recv())
        got["audio"] = (m["event"], base64.b64decode(m["audio"]))
        await ws.send(json.dumps({"type": "transcript.partial", "data": {"transcript": "two id", "language_code": "en-IN"}}))
        got["flush"] = json.loads(await ws.recv())
        await ws.send(json.dumps({"type": "transcript.final", "data": {"transcript": "two idli", "language_code": "en-IN"}}))

    async def main():
        srv, base = await _fake_sarvam(handler)
        try:
            stt = SarvamRealtimeSTT(api_key="k", ws_base=base, silence_ms=600)
            s = await stt.open(language="auto", sample_rate=16000)
            await s.send_audio(b"\x01\x00\x02\x00")
            evs = []
            async for ev in s.events():
                evs.append(ev)
                if ev.kind == "partial":
                    await s.speech_end()
                if ev.kind == "final":
                    break
            await s.close()
            return evs
        finally:
            srv.close()
    evs = asyncio.run(main())
    assert [e.kind for e in evs] == ["partial", "final"] and evs[-1].text == "two idli"
    assert got["path"].startswith("/speech-to-text-realtime/ws?") and "silence_duration_ms=600" in got["path"]
    assert "model=saaras%3Av4" in got["path"] and "sample_rate=16000" in got["path"] and got["key"] == "k"
    assert got["audio"] == ("audio_input", b"\x01\x00\x02\x00") and got["flush"] == {"event": "flush"}
    with pytest.raises(ValueError):
        asyncio.run(SarvamRealtimeSTT(api_key="k").open(sample_rate=44100))


def test_tts_adapter_speaks_documented_protocol():
    got = []

    async def handler(ws):
        for _ in range(3):
            got.append(json.loads(await ws.recv()))
        for part in (b"RIFFa", b"RIFFb"):
            await ws.send(json.dumps({"type": "audio", "data": {"audio": base64.b64encode(part).decode()}}))
        await ws.send(json.dumps({"type": "event", "data": {"event_type": "final"}}))

    async def main():
        srv, base = await _fake_sarvam(handler)
        try:
            tts = SarvamStreamingTTS(api_key="k", ws_base=base, codec="wav")
            return [c async for c in tts.stream("Namaste", language="hi-IN", speaker="aparna_hi_customer",
                                                model="bulbul:v4-flash")]
        finally:
            srv.close()
    assert asyncio.run(main()) == [b"RIFFa", b"RIFFb"]
    assert got == [{"type": "config", "data": {"language_code": "hi-IN", "speaker": "aparna_hi_customer",
                                               "output_audio_codec": "wav"}},
                   {"type": "text", "data": {"text": "Namaste"}}, {"type": "flush"}]


def test_ack_store_renders_once_caches_on_disk_and_reloads(tmp_path):
    from tests.b7_support import FakeTTS
    tts = FakeTTS()

    async def main():
        a = AckStore(tts, None, cache_dir=str(tmp_path))
        await a.warm("hi-IN", "bulbul:v4-flash", "aparna_hi_customer")
        await a.warm("hi-IN", "bulbul:v4-flash", "aparna_hi_customer")
        return a
    a = asyncio.run(main())
    cid = clip_id("bulbul:v4-flash", "aparna_hi_customer", "hi-IN", "ठीक है, एक सेकंड।")
    assert a.get(cid).audio.startswith(b"RIFF") and len(tts.calls) == 1
    b = AckStore(None, None, cache_dir=str(tmp_path))                     # new process: from disk, no TTS
    assert b.get(cid).text == "ठीक है, एक सेकंड।" and b.get("missing") is None
    assert a.planned("hi-IN", "bulbul:v4-flash", "aparna_hi_customer") == (cid, "ठीक है, एक सेकंड।")
