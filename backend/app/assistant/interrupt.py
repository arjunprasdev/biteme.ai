"""Barge-in for live turns (B7). The voice gateway marks a turn's task interrupted; the orchestrator checks the
mark before each model call and on every streamed delta, and ends the turn with what was said so far.

In-process only: the voice gateway runs the turn inline in the same API process (the WS kicks `run_inline`).
If a separate worker picks the turn up (after a crash), it is simply not interruptible — speech is still cut
at the gateway, so the user never hears it. B9 can move this to a DB/LISTEN flag for multi-process workers.
"""
from __future__ import annotations

import threading
import time

_lock = threading.Lock()
_marks: dict[str, float] = {}
TTL_S = 600


class Interrupted(Exception):
    """Raised inside the model stream callback; not a provider failure (does not trip the circuit breaker)."""


def interrupt(task_id) -> None:
    now = time.monotonic()
    with _lock:
        _marks[str(task_id)] = now
        for k in [k for k, t in _marks.items() if now - t > TTL_S]:
            _marks.pop(k, None)


def is_interrupted(task_id) -> bool:
    with _lock:
        return str(task_id) in _marks


def clear(task_id) -> None:
    with _lock:
        _marks.pop(str(task_id), None)
