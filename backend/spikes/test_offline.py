"""Offline checks for the spike harness (no network, no API key). Run: python -m pytest -q test_offline.py

Verifies request shapes and response parsing against the documented formats using httpx.MockTransport,
plus sample generation, WAV handling and report rendering. It does NOT prove the live API behaves this way —
that is what the real spike run is for.
"""
from __future__ import annotations

import io
import json
import os
import wave

import httpx
import numpy as np

os.environ.setdefault("SARVAM_API_KEY", "sk_test_offline")

import s01_chat, s02_router_decisions, s03_embeddings, s04_tts_stream, s05_stt_realtime, s06_docai_menu  # noqa: E402
import make_samples, run_all  # noqa: E402
from _common import RESULTS, SpikeResult  # noqa: E402


def mock_client(handler) -> httpx.Client:
    return httpx.Client(base_url="https://api.sarvam.ai", transport=httpx.MockTransport(handler),
                        headers={"api-subscription-key": "x"})


def test_chat_stream_parsing():
    sse = "".join(f"data: {json.dumps(e)}\n\n" for e in [
        {"choices": [{"delta": {"content": "Dal "}}]},
        {"choices": [{"delta": {"content": "rice"}}]},
        {"choices": [], "usage": {"completion_tokens": 2}}]) + "data: [DONE]\n\n"

    def h(req):
        body = json.loads(req.content)
        assert req.url.path == "/v2/chat/completions" and body["stream"] is True
        assert body["reasoning_effort"] is None            # live-path setting for sarvam-105b
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
    out = s01_chat.stream_once(mock_client(h), "sarvam-105b", "hi")
    assert out["text"] == "Dal rice" and out["chunks"] == 2 and out["ttft_ms"] is not None


def test_tool_call_parsing():
    def h(req):
        assert json.loads(req.content)["tools"][0]["function"]["name"] == "get_day"
        return httpx.Response(200, json={"choices": [{"message": {"tool_calls": [
            {"function": {"name": "get_day", "arguments": "{\"date\":\"2026-12-28\"}"}},
            {"function": {"name": "recommend_meals", "arguments": "{\"slot\":\"dinner\",\"anchor\":\"teriyaki noodles\"}"}}]}}]})
    t = s01_chat.tool_call(mock_client(h), "sarvam-105b-conversations")
    assert t["n_calls"] == 2 and t["names"] == ["get_day", "recommend_meals"]


def test_decisions_request_shape():
    def h(req):
        b = json.loads(req.content)
        assert req.url.path == "/v2/systemone" and b["model"] == "clef"
        q = b["questions"]["intent"]
        assert q["type"] == "choice" and len(q["criteria"]) == 25
        return httpx.Response(200, json={"answers": {"intent": {"type": "choice", "choice": "undo", "confidence": 0.97}}})
    choice, conf, _ = s02_router_decisions.ask(mock_client(h), "clef", "undo that")
    assert choice == "undo" and conf == 0.97


def test_embeddings_order():
    def h(req):
        n = len(json.loads(req.content)["input"])
        data = [{"index": i, "embedding": [float(i)] * 768} for i in reversed(range(n))]
        return httpx.Response(200, json={"data": data})
    vecs, _ = s03_embeddings.embed(mock_client(h), ["a", "b", "c"])
    assert [v[0] for v in vecs] == [0.0, 1.0, 2.0] and len(vecs[0]) == 768


def test_docai_job_lifecycle(tmp_path):
    img = tmp_path / "m.png"; img.write_bytes(b"\x89PNG fake")
    calls = {"status": 0}

    def h(req):
        if req.url.path == "/doc-ai/v1/job/extract":
            assert b'name="schema"' in req.content and "idempotency-key" in req.headers
            return httpx.Response(201, json={"job_id": "j1", "status": "pending"})
        if req.url.path == "/doc-ai/v1/job/j1/status":
            calls["status"] += 1
            return httpx.Response(200, json={"status": "running" if calls["status"] < 2 else "completed"})
        if req.url.path == "/doc-ai/v1/job/j1/results":
            return httpx.Response(200, json={"result": {"items": [{"name": "Masala Dosa", "price": 90}]},
                                             "annotations": {"items": [{"name": {"confidence": 0.98}}]}})
        return httpx.Response(404)
    res = SpikeResult("t_docai")
    s06_docai_menu.time.sleep = lambda *_: None
    s06_docai_menu.run_extract(mock_client(h), res, [img], "basic", "m[basic]")
    assert any(f.param == "m[basic] items" and f.value == 1 for f in res.facts)


def test_wav_join_and_resample(tmp_path):
    def wav_bytes(n, rate=22050):
        b = io.BytesIO()
        with wave.open(b, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
            w.writeframes((np.sin(np.arange(n) / 10) * 8000).astype(np.int16).tobytes())
        return b.getvalue()
    joined, info = s04_tts_stream.join_wav([wav_bytes(2205), wav_bytes(2205)])
    assert info == {"channels": 1, "sample_width": 2, "rate": 22050}
    p = tmp_path / "x.wav"; p.write_bytes(joined)
    pcm = s05_stt_realtime.load_pcm16k(p)
    assert abs(len(pcm) // 2 - 3200) <= 2        # 0.2 s at 16 kHz


def test_samples_and_report():
    paths = make_samples.main()
    assert len(paths) == 4 and all(p.exists() for p in paths)
    r = SpikeResult("s99_selftest"); r.fact("x", "y", 1, "doc"); r.save()
    try:
        report = run_all.render()
        assert "| x | y | 1 | measured |" in report.read_text()
    finally:
        (RESULTS / "s99_selftest.json").unlink()
