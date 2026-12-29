"""Shared helpers for Phase B0 spikes: config, HTTP client, timing, result recording.

Every spike writes backend/spikes/results/<spike>.json. run_all.py turns those files into the
facts table. Nothing here is imported by the app.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
SAMPLES = HERE / "samples"
RESULTS.mkdir(exist_ok=True)
SAMPLES.mkdir(exist_ok=True)

API_BASE = os.getenv("SARVAM_API_BASE", "https://api.sarvam.ai").rstrip("/")
WS_BASE = API_BASE.replace("https://", "wss://").replace("http://", "ws://")


def api_key() -> str:
    key = os.getenv("SARVAM_API_KEY", "").strip()
    if not key:
        sys.exit("SARVAM_API_KEY is not set. Copy backend/.env.example values into your shell first.")
    return key


def headers(json_body: bool = True) -> dict[str, str]:
    h = {"api-subscription-key": api_key()}
    if json_body:
        h["Content-Type"] = "application/json"
    return h


def client(timeout: float = 120.0) -> httpx.Client:
    return httpx.Client(base_url=API_BASE, headers=headers(), timeout=timeout)


@dataclass
class Fact:
    capability: str
    param: str
    value: Any
    source: str = ""            # doc URL the parameter came from
    measured: bool = True       # False = taken from docs, not observed in this run
    note: str = ""


@dataclass
class SpikeResult:
    spike: str
    facts: list[Fact] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)   # trimmed raw payloads for later inspection
    started_at: float = field(default_factory=time.time)

    def fact(self, capability: str, param: str, value: Any, source: str = "", measured: bool = True, note: str = "") -> None:
        self.facts.append(Fact(capability, param, value, source, measured, note))
        flag = "" if measured else " (doc)"
        print(f"  [{capability}] {param} = {value}{flag}{' — ' + note if note else ''}")

    def error(self, where: str, exc: BaseException | str) -> None:
        msg = f"{where}: {exc if isinstance(exc, str) else repr(exc)}"
        self.errors.append(msg)
        print(f"  ERROR {msg}")
        if not isinstance(exc, str):
            traceback.print_exc()

    def save(self) -> Path:
        path = RESULTS / f"{self.spike}.json"
        payload = {
            "spike": self.spike,
            "started_at": self.started_at,
            "duration_s": round(time.time() - self.started_at, 2),
            "facts": [f.__dict__ for f in self.facts],
            "errors": self.errors,
            "raw": self.raw,
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        print(f"→ wrote {path.relative_to(HERE.parent)}  ({len(self.facts)} facts, {len(self.errors)} errors)")
        return path


@contextmanager
def timer():
    """with timer() as t: ...; t() -> elapsed ms."""
    start = time.perf_counter()
    elapsed = {"ms": None}
    yield lambda: elapsed["ms"] if elapsed["ms"] is not None else (time.perf_counter() - start) * 1000
    elapsed["ms"] = (time.perf_counter() - start) * 1000


def pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = max(0, min(len(s) - 1, round((p / 100) * (len(s) - 1))))
    return round(s[k], 1)


def trim(obj: Any, limit: int = 4000) -> Any:
    text = json.dumps(obj, ensure_ascii=False, default=str)
    return obj if len(text) <= limit else text[:limit] + "…(trimmed)"
