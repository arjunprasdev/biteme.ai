"""Latency + status of every provider call, written to JSONL (compare with Indus credits)."""
import functools
import json
import os
import threading
import time
from datetime import datetime, timezone

from app.core.config import get_settings

_lock = threading.Lock()


def _write(rec: dict) -> None:
    path = get_settings().call_log_path
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with _lock, open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def traced(service: str):
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*a, **kw):
            t0, status, err = time.perf_counter(), "ok", None
            try:
                return fn(*a, **kw)
            except Exception as e:  # noqa: BLE001
                status, err = "error", f"{type(e).__name__}: {e}"[:400]
                raise
            finally:
                _write({"ts": datetime.now(timezone.utc).isoformat(), "service": service,
                        "fn": fn.__qualname__, "latency_ms": round((time.perf_counter() - t0) * 1000),
                        "status": status, "error": err})
        return wrapper
    return deco
