"""Per-provider timeout + circuit breaker (B3).

Usage:
    from app.providers.resilience import guarded
    text = guarded("sarvam_chat", client.chat, messages, timeout=20)

* Timeouts: prefer the client's own timeout (httpx `timeout=`) — `call_with_timeout` stops WAITING but
  cannot kill the worker thread. Both are applied: the client timeout should be <= the policy timeout.
* Breaker: CLOSED -> (N consecutive provider failures) -> OPEN (fail fast for `reset_after` s) ->
  HALF_OPEN (exactly one probe call) -> CLOSED on success / OPEN on failure.
* Only provider-health failures trip the breaker (timeouts, connection errors, HTTP 429/5xx).
  A 4xx caused by our request is raised but does not count.
* `ProviderError.retryable` is read by the task runner (retry with backoff vs fail the step).
* B9: every provider goes through a breaker — sync calls via `guarded`, streams via `guarded_iter` (sync
  iterators: Managed Agents) and `async_guard` (WebSockets: STT/TTS). State changes are logged as
  `breaker.open` / `breaker.closed` events; `breaker_states()` feeds /health. Wrapped errors are classified
  through their `__cause__` chain (an SDK timeout wrapped in ProviderError still trips the breaker).
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as _FutTimeout
from dataclasses import dataclass
from typing import Any, Callable, TypeVar

T = TypeVar("T")
log = logging.getLogger("biteme.providers")


class ProviderError(Exception):
    retryable = True

    def __init__(self, provider: str, message: str, *, retry_after: float | None = None):
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.retry_after = retry_after


class ProviderTimeout(ProviderError):
    pass


class CircuitOpen(ProviderError):
    pass


@dataclass(frozen=True)
class Policy:
    timeout: float            # seconds
    failure_threshold: int = 5
    reset_after: float = 30.0


# Timeouts are budgets for one call; tune from B0 latency measurements (docs/handoff/B0-facts.generated.md).
POLICIES: dict[str, Policy] = {
    "sarvam_chat": Policy(timeout=25),
    "sarvam_router": Policy(timeout=1, failure_threshold=3, reset_after=30),   # B4: Decisions API router
    "sarvam_stt": Policy(timeout=15),
    "sarvam_tts": Policy(timeout=10),
    "sarvam_translate": Policy(timeout=10),
    "sarvam_transliterate": Policy(timeout=10),
    "sarvam_lid": Policy(timeout=5, failure_threshold=5, reset_after=30),        # B7: language id
    "sarvam_embeddings": Policy(timeout=10),
    "sarvam_doc_ai": Policy(timeout=60, failure_threshold=3, reset_after=60),
    "sarvam_managed_agent": Policy(timeout=60, failure_threshold=3, reset_after=60),
    "menu_ocr": Policy(timeout=45, failure_threshold=3, reset_after=60),     # current v1 OCR path
    "supabase_storage": Policy(timeout=20),                                  # B5: menu photo download
    "web_search": Policy(timeout=10),
    "web_fetch": Policy(timeout=10, failure_threshold=5, reset_after=60),     # B6: re-read a cited panel page
    "ip_geo": Policy(timeout=3, failure_threshold=3, reset_after=60),         # B8: IP geolocation (best effort)
    "web_push": Policy(timeout=10, failure_threshold=10, reset_after=60),
}
DEFAULT_POLICY = Policy(timeout=20)


_FAIL_NAMES = ("ConnectError", "ReadTimeout", "ConnectTimeout", "RemoteProtocolError", "PoolTimeout",
               "WriteTimeout", "InvalidStatus", "InvalidStatusCode", "ConnectionClosedError", "APIConnectionError",
               "APITimeoutError", "InternalServerError", "ServiceUnavailableError", "RateLimitError")


def _counts_as_failure(e: BaseException | None, _depth: int = 0) -> bool:
    if e is None or _depth > 4:
        return False
    if isinstance(e, CircuitOpen):
        return False
    if isinstance(e, (ProviderTimeout, TimeoutError, ConnectionError)):
        return True
    status = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
    if isinstance(status, int):
        return status == 429 or status >= 500
    if type(e).__name__ in _FAIL_NAMES:
        return True
    return _counts_as_failure(e.__cause__, _depth + 1)


class CircuitBreaker:
    def __init__(self, name: str, policy: Policy, clock: Callable[[], float] = time.monotonic):
        self.name, self.policy, self.clock = name, policy, clock
        self._lock = threading.Lock()
        self.state = "closed"
        self.failures = 0
        self.opened_at = 0.0
        self._probe_in_flight = False

    def _before(self) -> bool:
        """Returns True if this call is the half-open probe."""
        with self._lock:
            if self.state == "open":
                waited = self.clock() - self.opened_at
                if waited < self.policy.reset_after:
                    raise CircuitOpen(self.name, "circuit open", retry_after=self.policy.reset_after - waited)
                self.state = "half_open"
            if self.state == "half_open":
                if self._probe_in_flight:
                    raise CircuitOpen(self.name, "circuit half-open; probe in flight", retry_after=1.0)
                self._probe_in_flight = True
                return True
            return False

    def _after(self, ok: bool, probe: bool) -> None:
        with self._lock:
            before = self.state
            if probe:
                self._probe_in_flight = False
            if ok:
                self.state, self.failures = "closed", 0
            else:
                self.failures += 1
                if probe or self.failures >= self.policy.failure_threshold:
                    self.state, self.opened_at = "open", self.clock()
            after, failures = self.state, self.failures
        if after != before and after in ("open", "closed"):
            log.log(logging.WARNING if after == "open" else logging.INFO, f"breaker.{after}",
                    extra={"data": {"provider": self.name, "failures": failures,
                                    "reset_after_s": self.policy.reset_after}})

    def record(self, probe: bool, exc: BaseException | None) -> None:
        """Outcome of a call admitted by `_before` (used by the stream guards)."""
        if exc is None:
            self._after(True, probe)
        elif _counts_as_failure(exc):
            self._after(False, probe)
        elif probe:
            self._after(True, probe)

    def call(self, fn: Callable[..., T], *a: Any, **kw: Any) -> T:
        probe = self._before()
        try:
            r = fn(*a, **kw)
        except BaseException as e:
            if _counts_as_failure(e):
                self._after(False, probe)
            elif probe:
                self._after(True, probe)     # provider answered (our 4xx): it is healthy
            raise
        self._after(True, probe)
        return r


_breakers: dict[str, CircuitBreaker] = {}
_breakers_lock = threading.Lock()
_pool = ThreadPoolExecutor(max_workers=32, thread_name_prefix="provider")


def breaker(provider: str) -> CircuitBreaker:
    with _breakers_lock:
        b = _breakers.get(provider)
        if b is None:
            b = _breakers[provider] = CircuitBreaker(provider, POLICIES.get(provider, DEFAULT_POLICY))
        return b


def reset_breakers() -> None:
    with _breakers_lock:
        _breakers.clear()


def call_with_timeout(provider: str, fn: Callable[..., T], timeout: float, *a: Any, **kw: Any) -> T:
    # copy the trace context (task/step/tool ids) into the pool thread so provider logs keep it
    fut = _pool.submit(contextvars.copy_context().run, fn, *a, **kw)
    try:
        return fut.result(timeout=timeout)
    except _FutTimeout:
        fut.cancel()
        raise ProviderTimeout(provider, f"no response within {timeout:g}s") from None


def guarded(provider: str, fn: Callable[..., T], *a: Any, timeout: float | None = None, **kw: Any) -> T:
    pol = POLICIES.get(provider, DEFAULT_POLICY)
    return breaker(provider).call(call_with_timeout, provider, fn, timeout or pol.timeout, *a, **kw)


def guarded_iter(provider: str, it_factory: Callable[[], Any]):
    """Breaker around a sync STREAM (Managed Agents events). Admission is checked when iteration starts; the
    outcome is recorded when the stream ends or raises. A consumer that stops early counts as success."""
    b = breaker(provider)
    probe = b._before()
    try:
        for x in it_factory():
            yield x
    except GeneratorExit:
        b.record(probe, None)
        raise
    except BaseException as e:
        b.record(probe, e)
        raise
    b.record(probe, None)


@contextlib.asynccontextmanager
async def async_guard(provider: str):
    """Breaker around an async block (WebSocket connect + stream: Saaras STT, Bulbul TTS). Raises CircuitOpen
    before connecting while the breaker is open. Timeouts stay with the WebSocket client / session logic."""
    b = breaker(provider)
    probe = b._before()
    try:
        yield b
    except BaseException as e:
        b.record(probe, None if isinstance(e, GeneratorExit) else e)
        raise
    b.record(probe, None)


def breaker_states() -> dict[str, dict]:
    """For /health or ops dashboards."""
    with _breakers_lock:
        return {n: {"state": b.state, "failures": b.failures} for n, b in _breakers.items()}
