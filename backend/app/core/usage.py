"""Token / unit / cost accounting per task, step and tool (B9).

    usage.record("sarvam_chat", "chat", model="sarvam-105b", input_tokens=812, output_tokens=64, latency_ms=900)

Attribution comes from the trace context (`app.core.obs`): task_id, task_kind, step_no, step and `tool`
(the assistant tool / action being executed; otherwise the step name; voice stages set it explicitly).
The user id travels in a separate ContextVar (`as_user`) so it is stored in `ai_usage.user_id` but never
written to logs.

Recording is fire-and-forget: events go to an in-process queue and a daemon thread batch-inserts them into
`ai_usage` (migration 012). Telemetry never blocks or fails the user path; on shutdown `flush()` drains it.

Providers are metered by thin proxies installed by `meter_services(services)` in `build_runtime`, so the
same accounting applies to real Sarvam clients and to the offline fakes used in tests/evals/smoke.
Cost = tokens or units × price from `data/pricing_v1.json` (override: BITEME_PRICING_FILE). Prices ship as
NULL (unverified) → `cost` stays NULL until someone fills them in; tokens/units are always stored.
"""
from __future__ import annotations

import contextlib
import contextvars
import functools
import json
import logging
import os
import queue
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator

from app.core import obs

log = logging.getLogger("biteme.usage")
_USER: contextvars.ContextVar[Any] = contextvars.ContextVar("biteme_usage_user", default=None)
PRICING_DEFAULT = Path(__file__).resolve().parents[2] / "data" / "pricing_v1.json"


@contextlib.contextmanager
def as_user(user_id: Any):
    tok = _USER.set(user_id)
    try:
        yield
    finally:
        _USER.reset(tok)


@dataclass
class UsageEvent:
    provider: str
    operation: str
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    units: float | None = None
    unit: str | None = None
    latency_ms: float | None = None
    ok: bool = True
    user_id: Any = None
    task_id: Any = None
    task_kind: str | None = None
    step_no: int | None = None
    step_name: str | None = None
    tool: str | None = None
    cost: float | None = None
    currency: str | None = None
    created_at: float = field(default_factory=time.time)


# ---------------------------------------------------------------- pricing
@functools.lru_cache(maxsize=4)
def _pricing(path: str) -> dict:
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        log.warning("pricing file %s unreadable; costs will be NULL", path)
        return {"prices": {}}


def pricing() -> dict:
    return _pricing(os.environ.get("BITEME_PRICING_FILE") or str(PRICING_DEFAULT))


def price_cost(ev: UsageEvent, table: dict | None = None) -> tuple[float | None, str | None]:
    """(cost, currency) or (None, None) when any needed price is missing. Never guesses."""
    table = table or pricing()
    prices = table.get("prices") or {}
    p = prices.get(f"{ev.provider}:{ev.model}") or prices.get(f"{ev.provider}:*")
    if not p:
        return None, None
    cur = table.get("currency")
    if "input_per_1k_tokens" in p or "output_per_1k_tokens" in p:
        if ev.input_tokens is None and ev.output_tokens is None:
            return None, None
        pin, pout = p.get("input_per_1k_tokens"), p.get("output_per_1k_tokens")
        if (ev.input_tokens and pin is None) or (ev.output_tokens and pout is None):
            return None, None
        return round((ev.input_tokens or 0) / 1000 * (pin or 0) + (ev.output_tokens or 0) / 1000 * (pout or 0), 6), cur
    if p.get("per_unit") is None or ev.units is None or (p.get("unit") and p["unit"] != ev.unit):
        return None, None
    return round(float(ev.units) / float(p.get("per") or 1) * float(p["per_unit"]), 6), cur


# ---------------------------------------------------------------- sink
class UsageSink:
    """Background batch writer into public.ai_usage. `flush()` blocks until the queue is written."""

    COLS = ("user_id", "task_id", "task_kind", "step_no", "step_name", "tool", "provider", "model", "operation",
            "input_tokens", "output_tokens", "units", "unit", "latency_ms", "ok", "cost", "currency")

    def __init__(self, factory, *, batch: int = 100, every: float = 1.0):
        self.factory, self.batch, self.every = factory, batch, every
        self.q: queue.Queue[UsageEvent | None] = queue.Queue(maxsize=10000)
        self._t: threading.Thread | None = None
        self._lock = threading.Lock()
        self.written = 0
        self.dropped = 0

    def put(self, ev: UsageEvent) -> None:
        self._ensure()
        try:
            self.q.put_nowait(ev)
        except queue.Full:
            self.dropped += 1

    def _ensure(self) -> None:
        with self._lock:
            if self._t is None or not self._t.is_alive():
                self._t = threading.Thread(target=self._loop, daemon=True, name="usage-sink")
                self._t.start()

    def _loop(self) -> None:
        while True:
            try:
                first = self.q.get(timeout=self.every)
            except queue.Empty:
                continue
            if first is None:
                self.q.task_done()
                return
            items = [first]
            while len(items) < self.batch:
                try:
                    nxt = self.q.get_nowait()
                except queue.Empty:
                    break
                if nxt is None:
                    self.q.put(None)                        # re-queue the stop marker after this batch
                    self.q.task_done()
                    break
                items.append(nxt)
            try:
                self._write(items)
            finally:
                for _ in items:
                    self.q.task_done()

    def _row(self, e: UsageEvent) -> tuple:
        d = asdict(e)
        d["user_id"] = str(e.user_id) if e.user_id is not None else None
        d["task_id"] = str(e.task_id) if e.task_id is not None else None
        return tuple(d[c] for c in self.COLS)

    def _write(self, items: list[UsageEvent]) -> None:
        sql = (f"insert into public.ai_usage ({', '.join(self.COLS)}) values ({', '.join(['%s'] * len(self.COLS))})")
        rows = [self._row(e) for e in items]
        try:
            with self.factory() as c:
                with c.cursor() as cur:
                    cur.executemany(sql, rows)
            self.written += len(rows)
            return
        except Exception as e:                           # noqa: BLE001 — e.g. a user deleted meanwhile (FK)
            log.info("usage batch insert failed (%s); retrying row by row", type(e).__name__)
        for r in rows:
            try:
                with self.factory() as c:
                    c.execute(sql, r)
                self.written += 1
            except Exception as e:                       # noqa: BLE001
                self.dropped += 1
                log.warning("usage row dropped: %s", type(e).__name__)

    def flush(self, timeout: float = 10.0) -> bool:
        if self._t is None:
            return True
        deadline = time.monotonic() + timeout
        while self.q.unfinished_tasks and time.monotonic() < deadline:
            time.sleep(0.01)
        return not self.q.unfinished_tasks

    def stop(self, timeout: float = 5.0) -> None:
        if self._t is not None and self._t.is_alive():
            self.flush(timeout)
            self.q.put(None)
            self._t.join(timeout)


_sink: UsageSink | None = None
_recent: list[UsageEvent] = []                 # last events (tests, /health debugging); bounded
_RECENT_MAX = 200


def set_sink(sink: UsageSink | None) -> UsageSink | None:
    global _sink
    prev, _sink = _sink, sink
    return prev


def get_sink() -> UsageSink | None:
    return _sink


def recent() -> list[UsageEvent]:
    return list(_recent)


def record(provider: str, operation: str, **kw: Any) -> UsageEvent:
    ctx = obs.current()
    ev = UsageEvent(provider=provider, operation=operation, **kw)
    ev.user_id = ev.user_id if ev.user_id is not None else _USER.get()
    ev.task_id = ev.task_id or ctx.get("task_id")
    ev.task_kind = ev.task_kind or ctx.get("task_kind")
    ev.step_no = ev.step_no if ev.step_no is not None else ctx.get("step_no")
    ev.step_name = ev.step_name or ctx.get("step")
    ev.tool = ev.tool or ctx.get("tool") or ctx.get("step")
    ev.cost, ev.currency = price_cost(ev)
    _recent.append(ev)
    del _recent[:-_RECENT_MAX]
    if log.isEnabledFor(logging.DEBUG):
        obs.event(log, "usage", logging.DEBUG, provider=provider, operation=operation, model=ev.model,
                  input_tokens=ev.input_tokens, output_tokens=ev.output_tokens, units=ev.units, unit=ev.unit,
                  latency_ms=ev.latency_ms, ok=ev.ok)
    if _sink is not None:
        _sink.put(ev)
    return ev


# ---------------------------------------------------------------- metering proxies
class _Proxy:
    """Delegates every attribute to the wrapped provider; subclasses override the billable methods."""
    provider = "unknown"

    def __init__(self, inner: Any):
        object.__setattr__(self, "_inner", inner)

    @property
    def __wrapped__(self):
        return self._inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self._inner, name, value)


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)


class MeteredChat(_Proxy):
    provider = "sarvam_chat"

    def complete(self, *, model: str, messages: list[dict], **kw: Any):
        t0 = time.perf_counter()
        try:
            res = self._inner.complete(model=model, messages=messages, **kw)
        except Exception:
            record(self.provider, "chat", model=model, latency_ms=_ms(t0), ok=False, units=1, unit="calls")
            raise
        u = getattr(res, "usage", None) or {}
        record(self.provider, "chat", model=getattr(res, "model", None) or model, latency_ms=_ms(t0),
               input_tokens=u.get("prompt_tokens"), output_tokens=u.get("completion_tokens"), units=1, unit="calls")
        return res


class MeteredTranslator(_Proxy):
    provider = "sarvam_translate"

    def translate(self, text: str, source: str, target: str):
        t0 = time.perf_counter()
        ok = False
        try:
            out = self._inner.translate(text, source, target)
            ok = True
            return out
        finally:
            record("sarvam_translate", "translate", model=getattr(self._inner, "model", None),
                   units=len(text or ""), unit="chars", latency_ms=_ms(t0), ok=ok)

    def identify(self, text: str):
        t0 = time.perf_counter()
        ok = False
        try:
            out = self._inner.identify(text)
            ok = True
            return out
        finally:
            record("sarvam_lid", "language_id", units=len((text or "")[:1000]), unit="chars", latency_ms=_ms(t0), ok=ok)

    def transliterate(self, text: str, source: str, target: str = "en-IN"):
        t0 = time.perf_counter()
        ok = False
        try:
            out = self._inner.transliterate(text, source, target)
            ok = True
            return out
        finally:
            record("sarvam_transliterate", "transliterate", model=getattr(self._inner, "model", None),
                   units=len(text or ""), unit="chars", latency_ms=_ms(t0), ok=ok)


class MeteredTTS(_Proxy):
    provider = "sarvam_tts"

    async def stream(self, text: str, *, language: str, speaker: str, model: str):
        t0, ok = time.perf_counter(), False
        try:
            async for chunk in self._inner.stream(text, language=language, speaker=speaker, model=model):
                yield chunk
            ok = True
        finally:
            record(self.provider, "tts", model=model, units=len(text or ""), unit="chars", latency_ms=_ms(t0), ok=ok,
                   tool=obs.current().get("tool") or "voice.tts")


class _MeteredSTTSession(_Proxy):
    def __init__(self, inner, sample_rate: int):
        super().__init__(inner)
        object.__setattr__(self, "_bytes", 0)
        object.__setattr__(self, "_rate", sample_rate)
        object.__setattr__(self, "_t0", time.perf_counter())
        object.__setattr__(self, "_done", False)

    async def send_audio(self, pcm: bytes) -> None:
        object.__setattr__(self, "_bytes", self._bytes + len(pcm or b""))
        await self._inner.send_audio(pcm)

    async def close(self) -> None:
        try:
            await self._inner.close()
        finally:
            if not self._done:
                object.__setattr__(self, "_done", True)
                record("sarvam_stt", "stt_stream", units=round(self._bytes / 2 / self._rate, 2), unit="audio_seconds",
                       latency_ms=_ms(self._t0), tool=obs.current().get("tool") or "voice.stt")


class MeteredSTT(_Proxy):
    provider = "sarvam_stt"

    async def open(self, *, language: str = "auto", sample_rate: int = 16000):
        sess = await self._inner.open(language=language, sample_rate=sample_rate)
        return _MeteredSTTSession(sess, sample_rate)


class MeteredDocAI(_Proxy):
    provider = "sarvam_doc_ai"

    def submit_extract(self, data: bytes, filename: str, idempotency_key: str):
        t0, ok = time.perf_counter(), False
        try:
            out = self._inner.submit_extract(data, filename, idempotency_key)
            ok = True
            return out
        finally:
            record(self.provider, "extract", model=getattr(self._inner, "mode", None), units=1, unit="pages",
                   latency_ms=_ms(t0), ok=ok)


class MeteredResearchAgent(_Proxy):
    provider = "sarvam_managed_agent"

    def _metered(self, op: str, it) -> Iterator[dict]:
        t0, ok = time.perf_counter(), False
        try:
            for ev in it:
                yield ev
            ok = True
        finally:
            record(self.provider, op, model=getattr(self._inner, "agent_version", None), units=1, unit="calls",
                   latency_ms=_ms(t0), ok=ok)

    def stream_turn(self, session_id: str, text: str):
        return self._metered("agent_turn", self._inner.stream_turn(session_id, text))

    def submit_tool_results(self, session_id: str, request_id: str, results: list[dict]):
        return self._metered("agent_tool_results", self._inner.submit_tool_results(session_id, request_id, results))


class MeteredDecisions(_Proxy):
    provider = "sarvam_router"

    def choose(self, *a: Any, **kw: Any):
        t0, ok = time.perf_counter(), False
        try:
            out = self._inner.choose(*a, **kw)
            ok = True
            return out
        finally:
            record(self.provider, "decide", model=getattr(self._inner, "model", None), units=1, unit="calls",
                   latency_ms=_ms(t0), ok=ok)


class MeteredFetcher(_Proxy):
    provider = "web_fetch"

    def text(self, url: str, allow=None):
        t0, ok = time.perf_counter(), False
        try:
            out = self._inner.text(url, allow)
            ok = True
            return out
        finally:
            record(self.provider, "fetch", units=1, unit="calls", latency_ms=_ms(t0), ok=ok)


WRAPPERS: dict[str, type[_Proxy]] = {"chat": MeteredChat, "translator": MeteredTranslator, "tts": MeteredTTS,
                                     "stt": MeteredSTT, "docai": MeteredDocAI, "research_agent": MeteredResearchAgent,
                                     "page_fetcher": MeteredFetcher}


def metered(obj: Any, key: str) -> Any:
    if obj is None or isinstance(obj, _Proxy) or key not in WRAPPERS:
        return obj
    return WRAPPERS[key](obj)


def meter_services(svc: dict[str, Any]) -> dict[str, Any]:
    """Idempotent; called by build_runtime. Set BITEME_USAGE_METERING=0 to disable."""
    if os.environ.get("BITEME_USAGE_METERING", "1").lower() in ("0", "false", "off", "no"):
        return svc
    for k in WRAPPERS:
        if svc.get(k) is not None:
            svc[k] = metered(svc[k], k)
    return svc


def summary(conn, *, since_hours: float = 24.0, group: tuple[str, ...] = ("tool", "provider", "model")) -> list[dict]:
    """Per-tool usage for ops reports (scripts/usage_report.py)."""
    allowed = {"tool", "provider", "model", "operation", "task_kind", "step_name"}
    cols = [g for g in group if g in allowed] or ["tool"]
    gl = ", ".join(cols)
    return conn.execute(
        f"""select {gl}, count(*) as calls, sum(input_tokens) as input_tokens, sum(output_tokens) as output_tokens,
                   sum(units) as units, min(unit) as unit, round(avg(latency_ms)::numeric, 1) as avg_ms,
                   sum(cost) as cost, min(currency) as currency, count(*) filter (where cost is null) as unpriced,
                   count(*) filter (where not ok) as errors
              from public.ai_usage where created_at > now() - make_interval(secs => %s)
             group by {gl} order by calls desc""", (since_hours * 3600,)).fetchall()
