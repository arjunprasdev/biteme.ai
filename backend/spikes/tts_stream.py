"""Bulbul TTS: WebSocket streaming (first-audio latency per flush, codecs, sentence-by-sentence), REST streaming,
speaker catalogue + the configured BiteMe speaker, the 11 languages, bulbul:v4-pro access, and which REST
language field name is accepted (`language_code` per the current SDK vs `target_language_code` in the backend).

  cd backend && python -m spikes.tts_stream [--model bulbul:v4-flash] [--speaker shubh_enhi_companion]
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import re
from typing import Any
from urllib.parse import urlencode

import httpx
from websockets.asyncio.client import connect

from spikes._audio import wav_duration_ms
from spikes._common import (
    OUT,
    Config,
    Report,
    SpikeError,
    call,
    check_blocked,
    cli,
    fmt_ms,
    http_client,
    now_ms,
    sdk_src,
    short,
    summarize,
)

NAME = "tts_stream"
SRC_WS = sdk_src("text_to_speech_streaming/client.py (connect)")
SRC_REST = sdk_src("text_to_speech/client.py (convert, convert_stream)")
REPLY = ("Here is a dinner that fits your goal. Dal tadka with jeera rice and a cucumber salad. "
         "It keeps you under your calories and adds twenty grams of protein.")
SENTENCES = [s.strip() for s in re.split(r"(?<=[.!?])\s+", REPLY) if s.strip()]
PHRASES = {
    "en-IN": "Your dinner suggestion is ready.",
    "hi-IN": "आपके रात के खाने का सुझाव तैयार है।",
    "bn-IN": "আপনার রাতের খাবারের পরামর্শ তৈরি।",
    "gu-IN": "તમારા રાત્રિભોજનનું સૂચન તૈયાર છે.",
    "kn-IN": "ನಿಮ್ಮ ರಾತ್ರಿ ಊಟದ ಸಲಹೆ ಸಿದ್ಧವಾಗಿದೆ.",
    "ml-IN": "നിങ്ങളുടെ അത്താഴ നിർദ്ദേശം തയ്യാറാണ്.",
    "mr-IN": "तुमच्या रात्रीच्या जेवणाची सूचना तयार आहे.",
    "od-IN": "ଆପଣଙ୍କ ରାତ୍ରି ଭୋଜନ ପରାମର୍ଶ ପ୍ରସ୍ତୁତ।",
    "pa-IN": "ਤੁਹਾਡੇ ਰਾਤ ਦੇ ਖਾਣੇ ਦਾ ਸੁਝਾਅ ਤਿਆਰ ਹੈ।",
    "ta-IN": "உங்கள் இரவு உணவு பரிந்துரை தயார்.",
    "te-IN": "మీ రాత్రి భోజన సూచన సిద్ధంగా ఉంది.",
}
CODECS = {"mp3": 22050, "linear16": 16000, "opus": 24000}


def configured_speaker() -> str:
    speaker = os.environ.get("SARVAM_TTS_SPEAKER", "")
    if not speaker:
        try:
            from app.core.config import get_settings
            speaker = get_settings().sarvam_tts_speaker
        except Exception:  # noqa: BLE001
            speaker = ""
    return speaker or "shubh_enhi_ads"


def parse_speakers(text: str) -> list[str]:
    """A wrong speaker returns 400 listing the valid ones; pull lowercase ids out of that message."""
    idx = text.lower().rfind("speakers")
    tail = text[idx + len("speakers"):] if idx >= 0 else text
    return sorted({t for t in re.findall(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)*\b", tail)
                   if t not in {"speaker", "speakers", "valid", "are", "for", "model", "the", "is", "one", "of", "must",
                                "be", "and", "or", "bulbul", "v3", "v4", "flash", "pro", "invalid", "not", "a", "allowed",
                                "biteme_invalid_speaker", "detail", "message", "error", "code", "request", "id"}})


async def ws_tts(cfg: Config, *, model: str, config: dict[str, Any], texts: list[str], timeout: float = 30) -> dict:
    """Open the TTS socket, send config, then text + flush per item; time the first audio after each flush."""
    url = f"{cfg.ws_url}/text-to-speech/ws?{urlencode({'model': model, 'send_completion_event': 'true'})}"
    t0 = now_ms()
    out: dict[str, Any] = {"utterances": [], "audio": b""}
    async with connect(url, additional_headers=cfg.headers(), ssl=cfg.ws_ssl(url), max_size=None,
                       open_timeout=15) as ws:
        out["ms_open"] = round(now_ms() - t0, 1)
        await ws.send(json.dumps({"type": "config", "data": config}))
        for text in texts:
            t_send = now_ms()
            await ws.send(json.dumps({"type": "text", "data": {"text": text}}))
            await ws.send(json.dumps({"type": "flush"}))
            first, chunks, size, ctype = None, 0, 0, None
            while True:
                raw = await asyncio.wait_for(ws.recv(), timeout)
                if isinstance(raw, bytes):
                    msg = {"type": "audio", "data": {"audio": base64.b64encode(raw).decode(), "content_type": "binary"}}
                else:
                    msg = json.loads(raw)
                if msg.get("type") == "audio":
                    first = first if first is not None else now_ms() - t_send
                    audio = base64.b64decode(msg["data"]["audio"])
                    chunks, size = chunks + 1, size + len(audio)
                    ctype = ctype or msg["data"].get("content_type")
                    out["audio"] += audio
                elif msg.get("type") == "event" and (msg.get("data") or {}).get("event_type") == "final":
                    break
                elif msg.get("type") == "error":
                    raise SpikeError(f"TTS socket error: {short(msg.get('data'))}")
            out["utterances"].append({"chars": len(text), "ms_first_audio": round(first, 1) if first else None,
                                      "ms_done": round(now_ms() - t_send, 1), "chunks": chunks, "bytes": size,
                                      "content_type": ctype})
    return out


async def rest_stream(client: httpx.AsyncClient, body: dict[str, Any]) -> dict[str, Any]:
    t0 = now_ms()
    first, size = None, 0
    async with client.stream("POST", "/text-to-speech/stream", json=body) as r:
        if r.status_code >= 400:
            text = (await r.aread()).decode(errors="replace")
            check_blocked(r.status_code, r.headers.get("content-type", ""), text)
            return {"status": r.status_code, "error": short(text, 200)}
        async for chunk in r.aiter_bytes():
            first = first if first is not None else now_ms() - t0
            size += len(chunk)
        ctype = r.headers.get("content-type")
    return {"status": 200, "ms_first_byte": round(first or 0, 1), "ms_total": round(now_ms() - t0, 1),
            "bytes": size, "content_type": ctype}


async def run(cfg: Config, report: Report, args: argparse.Namespace) -> None:
    model = args.model
    speaker = args.speaker or configured_speaker()
    report.documented("TTS WebSocket", "wss://…/text-to-speech/ws?model=…&send_completion_event=true",
                      "models bulbul:v3 | bulbul:v4-flash (v4-pro not on WS); messages config → text → flush; "
                      "idle close 60 s; ping keeps alive", SRC_WS)
    report.documented("TTS REST", "POST /text-to-speech · POST /text-to-speech/stream",
                      "2,500 / 3,500 chars (v4-pro 500); stream = raw chunked audio, default mp3", SRC_REST)
    report.documented("TTS voices", "speaker", "v4-flash personas <name>_<lang>_<style>, default shubh_enhi_ads; "
                      "v3: 37 names, default shubh", SRC_REST)
    async with http_client(cfg) as client:
        with report.step("speaker catalogue"):
            for m in (model, "bulbul:v3"):
                res = await call(client, "POST", "/text-to-speech", json={
                    "text": "Hi", "language_code": "en-IN", "model": m, "speaker": "biteme_invalid_speaker"})
                speakers = parse_speakers(short(res.body if res.body is not None else res.text, 100000))
                OUT.mkdir(parents=True, exist_ok=True)
                (OUT / f"tts_speakers_{m.replace(':', '_')}.json").write_text(json.dumps(speakers, indent=1))
                report.fact("TTS speakers", f"{m} (from the 400 for an invalid speaker)",
                            f"{len(speakers)} ids, e.g. {speakers[:6]}" if speakers else f"HTTP {res.status}, none parsed",
                            status="measured" if speakers else "unknown")
        with report.step("configured speaker + field name"):
            for field_name in ("language_code", "target_language_code"):
                res = await call(client, "POST", "/text-to-speech", json={
                    "text": "Hello from BiteMe.", field_name: "en-IN", "model": model, "speaker": speaker})
                report.fact("TTS REST language field", f"{field_name} with speaker={speaker}",
                            f"HTTP {res.status} {'' if res.ok else short(res.body or res.text, 120)}".strip(),
                            note="backend/app/providers/sarvam.py sends target_language_code")
        language = "en-IN"
        for codec, rate in CODECS.items():
            with report.step(f"ws {codec}"):
                cfg_msg = {"language_code": language, "speaker": speaker, "output_audio_codec": codec,
                           "speech_sample_rate": rate, "pace": 1.05}
                runs = [await ws_tts(cfg, model=model, config=cfg_msg, texts=[REPLY]) for _ in range(args.runs)]
                firsts = [r["utterances"][0]["ms_first_audio"] for r in runs]
                report.raw[f"ws_{codec}"] = [{k: v for k, v in r.items() if k != "audio"} for r in runs]
                u = runs[0]["utterances"][0]
                report.fact(f"TTS WS {model} {codec}@{rate}", f"first audio after flush ({len(REPLY)} chars)",
                            f"{fmt_ms(summarize(firsts))}; open {runs[0]['ms_open']} ms; {u['chunks']} chunks, "
                            f"{u['content_type']}")
                if codec == "mp3":
                    (OUT / "tts_sample.mp3").write_bytes(runs[0]["audio"])
        with report.step("ws sentence by sentence"):
            res = await ws_tts(cfg, model=model, texts=SENTENCES, config={
                "language_code": language, "speaker": speaker, "output_audio_codec": "mp3", "speech_sample_rate": 22050})
            report.raw["ws_sentences"] = res["utterances"]
            report.fact(f"TTS WS {model}", "first audio per sentence (one socket)",
                        [u["ms_first_audio"] for u in res["utterances"]])
        with report.step("rest stream"):
            samples = [await rest_stream(client, {"text": REPLY, "language_code": language, "model": model,
                                                  "speaker": speaker}) for _ in range(args.runs)]
            report.raw["rest_stream"] = samples
            ok = [s for s in samples if s["status"] == 200]
            report.fact(f"TTS REST stream {model}", "first byte",
                        f"{fmt_ms(summarize([s['ms_first_byte'] for s in ok]))}; {ok[0]['content_type'] if ok else samples[0]}")
        with report.step("languages"):
            per_lang = {}
            for lang, phrase in PHRASES.items():
                s = await rest_stream(client, {"text": phrase, "language_code": lang, "model": model})
                per_lang[lang] = s.get("ms_first_byte") if s["status"] == 200 else f"HTTP {s['status']}"
            report.raw["languages"] = per_lang
            report.fact(f"TTS languages {model}", "11 codes, default speaker (first byte ms)", per_lang)
        with report.step("v4-pro access"):
            res = await call(client, "POST", "/text-to-speech", json={
                "text": "<happy> Your dinner is ready!", "language_code": "en-IN", "model": "bulbul:v4-pro"})
            dur = None
            if res.ok and (res.body or {}).get("audios"):
                dur = wav_duration_ms(base64.b64decode(res.body["audios"][0]))
            report.fact("TTS bulbul:v4-pro", "REST access for this key",
                        f"HTTP {res.status}" + (f", {dur:.0f} ms audio in {res.ms} ms" if dur else
                                                f" {short(res.body or res.text, 120)}" if not res.ok else ""),
                        note="limited access per account; 422 = not enabled")


def add_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--model", default="bulbul:v4-flash")
    p.add_argument("--speaker", help="default: SARVAM_TTS_SPEAKER / backend setting (shubh_enhi_companion)")
    p.add_argument("--runs", type=int, default=3)


if __name__ == "__main__":
    cli(NAME, run, add_args)
