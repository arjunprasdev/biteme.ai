"""B0 · s04 — Bulbul v4 streaming TTS over WebSocket: first-audio latency, speakers, languages.

wss://api.sarvam.ai/text-to-speech/ws?model=bulbul:v4-flash&send_completion_event=true
Messages: config → text → flush; server sends audio (base64) then event(final).
Doc: https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/streaming-api/web-socket

Also writes samples/tts_<lang>.wav, used by s05 as real speech input.

Run:  python s04_tts_stream.py [--extra ta-IN:<speaker_id> ...]
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import time
import wave

from _common import SAMPLES, WS_BASE, SpikeResult, api_key, pct
from _ws import connect

DOC = "https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/streaming-api/web-socket"
MODEL = "bulbul:v4-flash"
# v4 persona ids are voice_language_style; v3 short names are rejected on v4.
DEFAULT_CASES = [
    ("en-IN", "simran_en_customer", "Here are three dinner ideas that fit your protein goal. Dal, rice and a salad is the best one."),
    ("hi-IN", "aparna_hi_customer", "आपके प्रोटीन लक्ष्य के लिए दाल, चावल और सलाद सबसे अच्छा रहेगा।"),
]
ACK = ("en-IN", "simran_en_customer", "Sure, one sec.")


async def synth(lang: str, speaker: str, text: str, codec: str = "wav") -> dict:
    url = f"{WS_BASE}/text-to-speech/ws?model={MODEL}&send_completion_event=true"
    t0 = time.perf_counter()
    first_audio = None
    chunks: list[bytes] = []
    events: list[dict] = []
    async with connect(url, {"Api-Subscription-Key": api_key()}) as ws:
        connected_ms = (time.perf_counter() - t0) * 1000
        await ws.send(json.dumps({"type": "config", "data": {"language_code": lang, "speaker": speaker,
                                                              "output_audio_codec": codec}}))
        t_text = time.perf_counter()
        await ws.send(json.dumps({"type": "text", "data": {"text": text}}))
        await ws.send(json.dumps({"type": "flush"}))
        async for raw in ws:
            msg = json.loads(raw)
            typ = msg.get("type")
            if typ == "audio":
                if first_audio is None:
                    first_audio = (time.perf_counter() - t_text) * 1000
                chunks.append(base64.b64decode(msg["data"]["audio"]))
            elif typ == "event":
                events.append(msg)
                if (msg.get("data") or {}).get("event_type") == "final":
                    break
            elif typ == "error":
                raise RuntimeError(msg)
    total = (time.perf_counter() - t_text) * 1000
    return {"connect_ms": connected_ms, "first_audio_ms": first_audio, "total_ms": total,
            "n_chunks": len(chunks), "bytes": sum(map(len, chunks)), "chunks": chunks, "events": events[:3]}


def join_wav(chunks: list[bytes]) -> tuple[bytes, dict]:
    """Chunks may each carry a RIFF header; keep PCM frames only and rebuild one WAV."""
    frames, params = [], None
    for ch in chunks:
        if ch[:4] == b"RIFF":
            with wave.open(io.BytesIO(ch)) as w:
                params = params or (w.getnchannels(), w.getsampwidth(), w.getframerate())
                frames.append(w.readframes(w.getnframes()))
        else:
            frames.append(ch)
    if params is None:
        raise ValueError("no WAV header in any chunk; codec is not wav")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(params[0]); w.setsampwidth(params[1]); w.setframerate(params[2])
        w.writeframes(b"".join(frames))
    return buf.getvalue(), {"channels": params[0], "sample_width": params[1], "rate": params[2]}


async def run(extra: list[str]) -> None:
    res = SpikeResult("s04_tts_stream")
    res.fact("tts", "model id", MODEL, DOC, measured=False)
    res.fact("tts", "endpoint", "wss /text-to-speech/ws (config→text→flush)", DOC, measured=False)
    cases = list(DEFAULT_CASES)
    for e in extra:
        lang, spk = e.split(":", 1)
        cases.append((lang, spk, "This is a BiteMe.ai voice test."))
    for lang, spk, text in cases:
        lat = []
        for i in range(3):
            try:
                out = await synth(lang, spk, text)
                lat.append(out["first_audio_ms"] or 0)
                if i == 0:
                    try:
                        wav, info = join_wav(out["chunks"])
                        (SAMPLES / f"tts_{lang}.wav").write_bytes(wav)
                        res.fact("tts", f"{lang} wav format", info, DOC)
                    except Exception as e:
                        res.error(f"{lang} wav join", e)
                    res.raw[f"{lang}.events"] = out["events"]
            except Exception as e:
                res.error(f"{lang}/{spk} run {i}", e)
        res.fact("tts", f"{lang} {spk} first-audio p50 ms", pct(lat, 50), DOC)
    lat = []
    for _ in range(5):
        try:
            lat.append((await synth(*ACK))["first_audio_ms"] or 0)
        except Exception as e:
            res.error("ack", e)
    res.fact("tts", "short ack first-audio p50 ms", pct(lat, 50), DOC,
             note="decides whether acks must be pre-rendered (budget 1.2 s end-of-speech→audio)")
    res.save()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--extra", nargs="*", default=[], help="lang:speaker_id pairs, e.g. ta-IN:<persona>")
    asyncio.run(run(ap.parse_args().extra))
