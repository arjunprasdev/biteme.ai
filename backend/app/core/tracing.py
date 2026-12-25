"""Logs latency + status of every provider call to JSONL.
Compare call counts here with the credit balance on Indus to learn the per-call cost."""
import functools
import json
import os
import threading
import time
from datetime import datetime, timezone

from app.core.config import get_settings

_lock = threading.Lock()


def _write(record: dict) -> None:
    path = get_settings().call_log_path
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with _lock, open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def traced(service: str):
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            start = time.perf_counter()
            status, err = "ok", None
            try:
                return fn(*args, **kwargs)
            except Exception as e:  # noqa: BLE001
                status, err = "error", f"{type(e).__name__}: {e}"[:500]
                raise
            finally:
                _write({
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "service": service,
                    "fn": fn.__qualname__,
                    "latency_ms": round((time.perf_counter() - start) * 1000),
                    "status": status,
                    "error": err,
                })
        return wrapper
    return deco
