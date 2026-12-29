"""Voice golden set (B7) — 40 utterances (English, Hindi, Tamil, Kannada) through the REAL voice gateway.

Each case runs in a fresh voice conversation over `WS /api/voice/stream` (FastAPI TestClient, real DB): optional
`setup` utterances first, then the case utterance injected through the STT path (transcript + detected language
+ confidence — no recorded audio is used). Checks per case: routed intent / tool (voice.trace), detected
language, ui.highlight for referents, read-back for low confidence, and that the spoken reply is in the user's
language. Latency (final transcript → first audio byte) is recorded per turn.

Modes
  offline (default): scripted STT/TTS, and a gloss translator built from each case's `en` field in place of
                     Sarvam Translate → measures OUR pipeline (routing, referents, language handling, overhead).
  --live:            Sarvam Translate/LID, chat and Bulbul TTS when SARVAM_API_KEY is set (STT stays text-injected).
Writes eval_runs(suite='voice') unless --no-record. Needs a dev/throwaway DB: it seeds the synthetic demo catalog
(removed afterwards if it was not there) and creates + deletes its own user.
"""
from __future__ import annotations

import argparse
import json
import os
import time
import uuid
from dataclasses import replace
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

SUITE, VERSION = "voice", "b7.1"
GOLDEN = Path(__file__).with_name("voice_golden.json")
THRESHOLDS = {"intent_acc": 0.95, "language_acc": 1.0, "localized_rate": 0.95}


def _pct(xs, p):
    xs = sorted(x for x in xs if x is not None)
    return round(xs[min(len(xs) - 1, int(len(xs) * p))], 1) if xs else None


def run(dsn: str, *, live: bool = False, record: bool = True, verbose: bool = False) -> dict:
    os.environ.setdefault("BITEME_ENV", "test")
    from fastapi.testclient import TestClient

    from app.api.v3.runtime import build_runtime
    from app.api.v3.standalone import create_app
    from app.core.settings_v3 import get_settings
    from app.voice.acks import AckStore
    from app.voice.session import VoiceSettings
    from evals.catalog_fixture import seed_catalog
    from evals.voice_support import FakeSTT, FakeTranslator, FakeTTS, VoiceClient, of, spoken, trace
    from scripts.seed_rules import seed
    from tests.b4_support import FakeChat

    cases = json.loads(GOLDEN.read_text(encoding="utf-8"))["cases"]
    get_settings.cache_clear()
    s = replace(get_settings(), env="test", inproc_worker=False)
    uid = uuid.uuid4()
    with psycopg.connect(dsn) as c:
        had_demo = c.execute("select count(*) from public.foods where source = 'demo'").fetchone()[0] > 0
        seed(c)
        seed_catalog(c)
        c.execute("insert into auth.users (id) values (%s)", (uid,))
        c.execute("""insert into public.profiles (user_id, diet_pref, region_state, preferred_language)
                     values (%s, 'veg', 'KA', 'en-IN')""", (uid,))
        c.execute("insert into public.goals (user_id, type, targets) values (%s, 'lose_weight', %s)",
                  (uid, Jsonb({"kcal": 1900, "protein_g": 80, "carbs_g": 230, "fat_g": 60})))
        c.commit()
    stt = FakeSTT()
    if live and os.environ.get("SARVAM_API_KEY"):
        from app.providers.sarvam_chat import default_chat
        from app.providers.sarvam_text import default_translator
        from app.providers.sarvam_tts import default_tts
        translator, tts, chat, mode = default_translator(), default_tts(), default_chat(), "live"
    else:
        translator = FakeTranslator({c["text"]: c["en"] for c in cases if c.get("en")})
        tts, chat, mode = FakeTTS(), FakeChat(default="Okay."), "offline"
    rt = build_runtime(s, dsn=dsn, services={
        "chat": chat, "reco_critic": None, "stt": stt, "tts": tts, "translator": translator,
        "ack_store": AckStore(tts, translator, cache_dir=os.environ.get("BITEME_VOICE_ACK_DIR", ".voice_acks")),
        "voice_settings": VoiceSettings(poll_s=0.01, speech_wait_s=15),
        "rate_limiter": None})                              # B9: an eval is not a user; no per-user limits
    client = TestClient(create_app(rt))
    results = []
    t0 = time.perf_counter()
    try:
        for case in cases:
            with psycopg.connect(dsn) as c:              # fresh conversation per case
                c.execute("update public.conversation_state set expires_at = now() - interval '1 second' "
                          "where user_id = %s", (uid,))
                c.commit()
            with client.websocket_connect("/api/voice/stream", headers={"X-Debug-User-Id": str(uid)}) as ws:
                v = VoiceClient(ws, stt)
                v.start(language="auto")
                for u in case.get("setup") or []:
                    v.say(u, lang="en-IN", conf=0.95)
                msgs = v.say(case["text"], lang=case["lang"], conf=case.get("conf", 0.95))
            tr, said, exp = trace(msgs), spoken(msgs), case["expect"]
            fails = []
            if tr["intent"] != exp["intent"]:
                fails.append(f"intent {tr['intent']} != {exp['intent']}")
            if exp.get("tool") and tr["tool"] != exp["tool"]:
                fails.append(f"tool {tr['tool']} != {exp['tool']}")
            if tr["language"] != case["lang"]:
                fails.append(f"language {tr['language']} != {case['lang']}")
            if exp.get("highlight") and not of(msgs, "ui.highlight"):
                fails.append("no ui.highlight")
            if exp.get("source") and tr["route_source"] != exp["source"]:
                fails.append(f"source {tr['route_source']} != {exp['source']}")
            if spoken(msgs) and tr and tr.get("final_to_first_audio_ms") is None and not exp.get("no_audio"):
                fails.append("reply was not spoken (no first audio)")
            if exp.get("draft_items") is not None:
                drafts = [m["data"]["card"] for m in of(msgs, "card") if m["data"]["card"].get("card") == "log_draft"]
                names = [i["name"] for i in drafts[-1]["items"]] if drafts else None
                if names != exp["draft_items"]:
                    fails.append(f"draft items {names} != {exp['draft_items']}")
            if exp.get("clarify") and ("did i get that right" not in said.lower() or tr["tool"]):
                fails.append("no read-back / acted on a low-confidence transcript")
            localized = None
            if not case["lang"].startswith("en"):
                if mode == "offline":
                    localized = said.startswith(f"[{case['lang']}]")
                else:
                    try:
                        localized = translator.identify(said)[0] == case["lang"]
                    except Exception:                     # noqa: BLE001
                        localized = None
                if localized is False:
                    fails.append("reply not in the user's language")
            results.append({"id": case["id"], "lang": case["lang"], "ok": not fails, "fails": fails,
                            "intent": tr["intent"], "localized": localized, "said": said[:160],
                            "final_to_first_audio_ms": tr["final_to_first_audio_ms"],
                            "speech_end_to_first_audio_ms": tr["speech_end_to_first_audio_ms"], "fast": tr["fast"]})
            if verbose:
                r = results[-1]
                print(("PASS " if r["ok"] else "FAIL ") + f"{r['id']} [{r['lang']}] {case['text']!r} → {r['intent']}"
                      f" {r['final_to_first_audio_ms']}ms | {r['said'][:90]}")
                for f in fails:
                    print("     ✗ " + f)
    finally:
        with psycopg.connect(dsn) as c:
            c.execute("delete from auth.users where id = %s", (uid,))
            if not had_demo:
                c.execute("delete from public.foods where source = 'demo'")
            c.commit()
        get_settings.cache_clear()
    n = len(results)
    by_lang: dict[str, dict] = {}
    for r in results:
        b = by_lang.setdefault(r["lang"], {"n": 0, "passed": 0})
        b["n"] += 1
        b["passed"] += int(r["ok"])
    non_en = [r for r in results if not r["lang"].startswith("en")]
    lat = [r["final_to_first_audio_ms"] for r in results]
    metrics = {
        "mode": mode, "n": n, "passed": sum(r["ok"] for r in results), "by_language": by_lang,
        "intent_acc": round(sum(not any(f.startswith("intent") for f in r["fails"]) for r in results) / n, 3),
        "language_acc": round(sum(not any(f.startswith("language") for f in r["fails"]) for r in results) / n, 3),
        "localized_rate": round(sum(bool(r["localized"]) for r in non_en) / len(non_en), 3) if non_en else None,
        "audio_coverage": f"{sum(x is not None for x in lat)}/{len(lat)}",
        "final_to_first_audio_ms_p50": _pct(lat, 0.5), "final_to_first_audio_ms_p95": _pct(lat, 0.95),
        "failures": [{"id": r["id"], "why": r["fails"]} for r in results if not r["ok"]],
        "wall_s": round(time.perf_counter() - t0, 2),
    }
    passed = all((metrics[k] or 0) >= v for k, v in THRESHOLDS.items())
    if record:
        with psycopg.connect(dsn) as c:
            c.execute("""insert into public.eval_runs (suite, model, prompt_version, agent_version, metrics, passed, notes)
                         values (%s, %s, %s, %s, %s, %s, %s)""",
                      (SUITE, "heuristics+referents" + (" + live Sarvam" if mode == "live" else " (no LLM)"), VERSION,
                       None, Jsonb(metrics), passed,
                       "text-injected transcripts (no recorded audio); offline = gloss translator + fake TTS, so "
                       "latency is pipeline overhead only" if mode == "offline" else "live Sarvam text/TTS/chat; STT "
                       "text-injected"))
            c.commit()
    # B9 fix: `metrics["passed"]` (a case COUNT) used to overwrite the boolean, so the CLI exit code / gate was
    # green whenever at least one case passed. The boolean now wins; the count is `passed_cases`.
    return {**metrics, "passed_cases": metrics["passed"], "passed": passed}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--no-record", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    res = run(a.dsn, live=a.live, record=not a.no_record, verbose=a.verbose)
    print(json.dumps({k: v for k, v in res.items() if k != "failures"}, indent=1, ensure_ascii=False))
    for f in res["failures"]:
        print("FAIL", f)
    raise SystemExit(0 if res["passed"] else 1)
