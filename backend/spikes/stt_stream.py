"""Saaras v4 streaming STT. Streams 16 kHz PCM in real time (100 ms frames) and measures partial captions,
the end-of-speech signal, language detection and final-transcript latency after speech really ended.

  * /speech-to-text-realtime/ws  (partials; stream_type fast | balanced; VAD events; language_code=auto)
  * /speech-to-text/ws           (the other streaming endpoint: VAD START/END_SPEECH events + transcripts)

Test audio is synthesised with Bulbul unless you pass your own 16-bit WAV clips (any rate; resampled to 16 kHz).

  cd backend && python -m spikes.stt_stream [--audio a.wav --audio-lang hi-IN] [--stream-types fast,balanced]
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from spikes._audio import Clip, frames, pad, speech_bounds_ms, synthesize_wav, wav_to_pcm
from spikes._common import Config, Report, cli, fmt_ms, http_client, now_ms, sdk_src, summarize

NAME = "stt_stream"
SRC_RT = sdk_src("speech_to_text_realtime_streaming/client.py + types/realtime_*.py")
SRC_WS = sdk_src("speech_to_text_streaming/client.py + types/speech_to_text_streaming_response.py")
FRAME_MS = 100
LEAD_MS, TAIL_MS = 300, 1800
TEST_CLIPS = [
    ("en", "en-IN", "I had two idlis with sambar and a filter coffee for breakfast."),
    ("hi", "hi-IN", "आज रात के खाने में कुछ हल्का और प्रोटीन वाला सुझाइए।"),
]


def word_overlap(expected: str, got: str) -> float:
    norm = lambda s: re.findall(r"\w+", s.lower())  # noqa: E731
    want, have = norm(expected), set(norm(got))
    return round(sum(w in have for w in want) / len(want), 2) if want else 0.0


async def load_clips(cfg: Config, args: argparse.Namespace) -> list[Clip]:
    if args.audio:
        clips = []
        for path in args.audio:
            pcm, rate = wav_to_pcm(Path(path).read_bytes())
            clips.append(Clip(Path(path).stem, args.audio_lang, args.audio_text or "", pcm, rate))
        return clips
    async with http_client(cfg) as client:
        out = []
        for label, lang, text in TEST_CLIPS:
            pcm, rate = wav_to_pcm(await synthesize_wav(client, text, lang))
            out.append(Clip(label, lang, text, pcm, rate))
        return out


async def receive(ws: Any, sender: asyncio.Task, *, done: Any, idle_ms: float) -> list[tuple[float, Any]]:
    """Collect (arrival ms, message) until `done(msg)`, the socket closes, or `idle_ms` passes with nothing new
    after the sender has finished."""
    got: list[tuple[float, Any]] = []
    last = now_ms()
    while True:
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=0.5)
        except (asyncio.TimeoutError, TimeoutError):
            if sender.done() and now_ms() - last > idle_ms:
                return got
            continue
        except ConnectionClosed:
            return got
        last = now_ms()
        msg = json.loads(raw) if isinstance(raw, str) else {"event": "binary", "type": "binary", "bytes": len(raw)}
        got.append((last, msg))
        if done(msg):
            return got


async def stream_pcm(ws: Any, pcm: bytes, rate: int, encode: Any, t_ref: list[float]) -> None:
    """Send frames paced at real time; t_ref[0] is set when the first frame leaves."""
    start = None
    for i, frame in enumerate(frames(pcm, rate, FRAME_MS)):
        if start is None:
            start = now_ms()
            t_ref[0] = start
        await ws.send(json.dumps(encode(frame)))
        delay = start + (i + 1) * FRAME_MS - now_ms()
        if delay > 0:
            await asyncio.sleep(delay / 1000)


async def realtime(cfg: Config, clip: Clip, *, stream_type: str, language: str) -> dict[str, Any]:
    params = {"language_code": language, "model": "saaras:v4", "stream_type": stream_type, "mode": "transcribe",
              "encoding": "linear16", "sample_rate": str(clip.sample_rate)}
    url = f"{cfg.ws_url}/speech-to-text-realtime/ws?{urlencode(params)}"
    audio = pad(clip.pcm, clip.sample_rate, lead_ms=LEAD_MS, tail_ms=TAIL_MS)
    speech_start, speech_end = speech_bounds_ms(audio, clip.sample_rate)
    t_ref = [0.0]
    t_connect = now_ms()
    async with connect(url, additional_headers=cfg.headers(), ssl=cfg.ws_ssl(url), max_size=None, open_timeout=15) as ws:
        ms_open = now_ms() - t_connect

        async def sender() -> None:
            await stream_pcm(ws, audio, clip.sample_rate,
                             lambda f: {"event": "audio_input", "audio": base64.b64encode(f).decode()}, t_ref)
            await ws.send(json.dumps({"event": "end"}))

        task = asyncio.create_task(sender())
        try:
            got = await receive(ws, task, idle_ms=8000, done=lambda m: m.get("event") == "session.end" or (
                m.get("event") == "error" and m.get("is_fatal")))
        finally:
            task.cancel()
    events = [{"t": round(t - (t_ref[0] or t_connect), 1), **msg} for t, msg in got]
    return summarize_events(events, clip, speech_start, speech_end, round(ms_open, 1))


def summarize_events(events: list[dict[str, Any]], clip: Clip, speech_start: float, speech_end: float,
                     ms_open: float) -> dict[str, Any]:
    def first(kind: str) -> dict[str, Any] | None:
        return next((e for e in events if e.get("event") == kind), None)

    partials = [e for e in events if e.get("event") == "transcript.partial"]
    finals = [e for e in events if e.get("event") == "transcript.final"]
    vad_start = first("vad.speech_start")
    vad_end = first("vad.speech_end")
    final_text = " ".join(e.get("text", "") for e in finals).strip()
    begin = first("session.begin") or {}
    return {
        "ms_open": ms_open, "speech_ms": [speech_start, speech_end], "session_config": begin.get("config"),
        "event_types": sorted({e.get("event", "?") for e in events}),
        "partials": len(partials),
        "first_partial_after_speech_start": partials[0]["t"] - speech_start if partials else None,
        "vad_start_after_speech_start": vad_start["t"] - speech_start if vad_start else None,
        "vad_end_after_speech_end": vad_end["t"] - speech_end if vad_end else None,
        "final_after_speech_end": finals[-1]["t"] - speech_end if finals else None,
        "final_after_vad_end": finals[-1]["t"] - vad_end["t"] if finals and vad_end else None,
        "final_text": final_text, "word_overlap": word_overlap(clip.text, final_text) if clip.text else None,
        "language": next((e.get("language") for e in finals if e.get("language")), None),
        "language_confidence": next((e.get("language_confidence") for e in finals if e.get("language_confidence")), None),
        "errors": [e for e in events if e.get("event") == "error"],
    }


async def classic(cfg: Config, clip: Clip) -> dict[str, Any]:
    params = {"language-code": "unknown", "model": "saaras:v4", "mode": "transcribe", "sample_rate": str(clip.sample_rate),
              "input_audio_codec": "pcm_s16le", "vad_signals": "true", "flush_signal": "true"}
    url = f"{cfg.ws_url}/speech-to-text/ws?{urlencode(params)}"
    audio = pad(clip.pcm, clip.sample_rate, lead_ms=LEAD_MS, tail_ms=TAIL_MS)
    _, speech_end = speech_bounds_ms(audio, clip.sample_rate)
    t_ref = [0.0]
    async with connect(url, additional_headers=cfg.headers(), ssl=cfg.ws_ssl(url), max_size=None, open_timeout=15) as ws:
        async def sender() -> None:
            await stream_pcm(ws, audio, clip.sample_rate, lambda f: {"audio": {
                "data": base64.b64encode(f).decode(), "sample_rate": clip.sample_rate, "encoding": "audio/wav"}}, t_ref)
            await ws.send(json.dumps({"type": "flush"}))

        task = asyncio.create_task(sender())
        try:
            got = await receive(ws, task, idle_ms=5000, done=lambda m: m.get("type") == "error")
        finally:
            task.cancel()
    events = [{"t": round(t - t_ref[0], 1), **msg} for t, msg in got]
    data = [e for e in events if e.get("type") == "data"]
    signals = [(e.get("data") or {}).get("signal_type") for e in events if e.get("type") == "events"]
    end_evt = next((e for e in events if (e.get("data") or {}).get("signal_type") == "END_SPEECH"), None)
    return {"message_types": sorted({e.get("type", "?") for e in events}), "signals": signals,
            "transcripts": [(e["t"], (e.get("data") or {}).get("transcript")) for e in data],
            "language": next(((e.get("data") or {}).get("language_code") for e in data), None),
            "end_speech_after_speech_end": end_evt["t"] - speech_end if end_evt else None,
            "final_after_speech_end": data[-1]["t"] - speech_end if data else None,
            "errors": [e for e in events if e.get("type") == "error"]}


async def run(cfg: Config, report: Report, args: argparse.Namespace) -> None:
    report.documented("STT realtime WS", "wss://…/speech-to-text-realtime/ws", "model saaras:v4 (default); stream_type "
                      "fast|balanced|simulated; endpointing vad|manual; encoding linear16|linear32|mulaw|alaw; "
                      "8 or 16 kHz; language_code auto|<23 codes, Odia = or-IN>", SRC_RT)
    report.documented("STT realtime events", "server → client", "session.begin, vad.speech_start, transcript.partial, "
                      "vad.speech_end, transcript.final (language + language_confidence when auto), session.end, error; "
                      "no confidence on transcripts; 60 s inactivity close", SRC_RT)
    report.documented("STT streaming WS", "wss://…/speech-to-text/ws", "language-code unknown = auto-detect (Odia = "
                      "od-IN); vad_signals → START_SPEECH/END_SPEECH; flush_signal; modes transcribe|translate|verbatim|"
                      "translit|codemix", SRC_WS)
    clips: list[Clip] = []
    with report.step("test audio"):
        clips = await load_clips(cfg, args)
        report.raw["clips"] = [{"label": c.label, "language": c.language, "ms": round(c.duration_ms)} for c in clips]
    runs: dict[str, list[dict[str, Any]]] = {}
    for stream_type in [s.strip() for s in args.stream_types.split(",") if s.strip()]:
        for clip in clips:
            with report.step(f"realtime {stream_type} {clip.label}"):
                res = await realtime(cfg, clip, stream_type=stream_type, language=args.language)
                runs.setdefault(stream_type, []).append(res)
                report.raw[f"realtime_{stream_type}_{clip.label}"] = res
                report.fact(f"STT realtime {stream_type} [{clip.label}]", "events / partials / language",
                            f"{res['event_types']}; {res['partials']} partials; lang {res['language']} "
                            f"({res['language_confidence']}); overlap {res['word_overlap']}")
    for stream_type, results in runs.items():
        report.fact(f"STT realtime {stream_type}", "first partial after speech start",
                    fmt_ms(summarize([r["first_partial_after_speech_start"] for r in results])))
        report.fact(f"STT realtime {stream_type}", "vad.speech_end after real end of speech",
                    fmt_ms(summarize([r["vad_end_after_speech_end"] for r in results])))
        report.fact(f"STT realtime {stream_type}", "transcript.final after real end of speech",
                    fmt_ms(summarize([r["final_after_speech_end"] for r in results])),
                    note="the 'end of speech → text' part of the < 1.2 s voice budget")
    if not args.skip_classic:
        for clip in clips:
            with report.step(f"classic ws {clip.label}"):
                res = await classic(cfg, clip)
                report.raw[f"classic_{clip.label}"] = res
                report.fact(f"STT /speech-to-text/ws [{clip.label}]", "message types / signals / language",
                            f"{res['message_types']}; {res['signals']}; lang {res['language']}; "
                            f"final +{res['final_after_speech_end']} ms after speech end")


def add_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--audio", action="append", help="16-bit WAV clip (repeatable); default: synthesised en + hi")
    p.add_argument("--audio-lang", default="unknown", help="language of --audio clips (for the report only)")
    p.add_argument("--audio-text", help="expected transcript of --audio (for word overlap)")
    p.add_argument("--stream-types", default="fast,balanced")
    p.add_argument("--language", default="auto", help="realtime language_code (auto = detect)")
    p.add_argument("--skip-classic", action="store_true", help="skip /speech-to-text/ws")


if __name__ == "__main__":
    cli(NAME, run, add_args)
