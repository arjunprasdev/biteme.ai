"""B0 · s05 — Saaras v4 realtime streaming STT: partials, end-of-turn, language detection, latency.

wss://api.sarvam.ai/speech-to-text-realtime/ws?language_code=auto&model=saaras:v4&...
Audio messages: {"event": "audio_input", "audio": "<base64 linear16>"}.
Doc: https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming

Input: --audio file.wav (any rate/channels; resampled to 16 kHz mono s16). Default: samples/tts_*.wav from s04.
The audio is paced in real time (100 ms frames) followed by 1.5 s of silence so server VAD ends the turn.
All server message types are recorded raw, so B7 can bind to exact field names.

Run:  python s05_stt_realtime.py [--audio path.wav ...]
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import time
import wave
from pathlib import Path

import numpy as np

from _common import SAMPLES, WS_BASE, SpikeResult, api_key
from _ws import connect

DOC = "https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming"
RATE = 16000
FRAME_MS = 100


def load_pcm16k(path: Path) -> bytes:
    with wave.open(str(path)) as w:
        ch, sw, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(w.getnframes())
    if sw != 2:
        raise ValueError(f"{path}: expected 16-bit PCM, got {sw * 8}-bit")
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if rate != RATE:
        n = int(len(x) * RATE / rate)
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    return np.clip(x, -32768, 32767).astype(np.int16).tobytes()


def kind(msg: dict) -> str:
    return str(msg.get("type") or msg.get("event") or "?")


async def stream(path: Path) -> dict:
    pcm = load_pcm16k(path)
    qs = "language_code=auto&model=saaras:v4&mode=transcribe&encoding=linear16&sample_rate=16000&endpointing=vad"
    url = f"{WS_BASE}/speech-to-text-realtime/ws?{qs}"
    frame = RATE * 2 * FRAME_MS // 1000
    msgs: list[dict] = []
    t_first_audio = t_speech_end = None
    first_partial = first_final = None

    async with connect(url, {"api-subscription-key": api_key()}) as ws:
        async def sender():
            nonlocal t_first_audio, t_speech_end
            silence = b"\x00" * frame
            for i in range(0, len(pcm), frame):
                if t_first_audio is None:
                    t_first_audio = time.perf_counter()
                await ws.send(json.dumps({"event": "audio_input", "audio": base64.b64encode(pcm[i:i + frame]).decode()}))
                await asyncio.sleep(FRAME_MS / 1000)
            t_speech_end = time.perf_counter()
            for _ in range(15):
                await ws.send(json.dumps({"event": "audio_input", "audio": base64.b64encode(silence).decode()}))
                await asyncio.sleep(FRAME_MS / 1000)

        async def receiver():
            nonlocal first_partial, first_final
            async for raw in ws:
                msg = json.loads(raw)
                msg["_t"] = time.perf_counter()
                msgs.append(msg)
                k = kind(msg)
                if "partial" in k and first_partial is None:
                    first_partial = msg["_t"]
                if "final" in k and first_final is None:
                    first_final = msg["_t"]
                    return
                if "error" in k and (msg.get("is_fatal") or (msg.get("data") or {}).get("is_fatal")):
                    raise RuntimeError(msg)

        send_task = asyncio.create_task(sender())
        try:
            await asyncio.wait_for(receiver(), timeout=len(pcm) / (RATE * 2) + 15)
        finally:
            send_task.cancel()

    def ms(a, b):
        return round((a - b) * 1000, 1) if a and b else None

    finals = [m for m in msgs if "final" in kind(m)]
    return {"audio_s": round(len(pcm) / (RATE * 2), 2),
            "first_partial_after_audio_start_ms": ms(first_partial, t_first_audio),
            "final_after_speech_end_ms": ms(first_final, t_speech_end),
            "message_types": sorted({kind(m) for m in msgs}),
            "final_sample": {k: v for k, v in (finals[0] if finals else {}).items() if k != "_t"},
            "partial_count": sum("partial" in kind(m) for m in msgs)}


async def run(paths: list[Path]) -> None:
    res = SpikeResult("s05_stt_realtime")
    res.fact("stt", "endpoint", "wss /speech-to-text-realtime/ws (saaras:v4)", DOC, measured=False)
    res.fact("stt", "accepted sample rates", "8000 / 16000 only", DOC, measured=False)
    if not paths:
        paths = sorted(SAMPLES.glob("tts_*.wav"))
    if not paths:
        res.error("input", "no audio: run s04_tts_stream.py first or pass --audio")
    for p in paths:
        try:
            out = await stream(p)
            res.raw[p.name] = out
            res.fact("stt", f"{p.name} first partial ms", out["first_partial_after_audio_start_ms"], DOC)
            res.fact("stt", f"{p.name} end-of-speech→final ms", out["final_after_speech_end_ms"], DOC,
                     note="includes ~1 s server VAD silence_duration_ms default")
            res.fact("stt", f"{p.name} server message types", out["message_types"], DOC)
        except Exception as e:
            res.error(p.name, e)
    res.save()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", nargs="*", type=Path, default=[])
    asyncio.run(run(ap.parse_args().audio))
