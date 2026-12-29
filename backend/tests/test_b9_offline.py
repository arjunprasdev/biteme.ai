"""B9 offline tests (no database): structured logs + trace context, rate-limit config, breakers on every
provider, usage metering + pricing, privacy guard at the agent boundary, .env.example completeness."""
from __future__ import annotations

import asyncio
import io
import json
import logging
import re
from pathlib import Path

import pytest

from app.core import obs, ratelimit, usage
from app.providers import resilience as R

BACKEND = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- structured logs
def test_scope_nests_and_builds_step_id():
    with obs.scope(task_id="t1", task_kind="recommend"):
        with obs.scope(step_no=2, step="rank"):
            c = obs.current()
            assert c["task_id"] == "t1" and c["step_id"] == "t1/2" and c["step"] == "rank"
        assert "step_no" not in obs.current()
    assert obs.current() == {}


def test_json_formatter_carries_ids_and_data():
    buf = io.StringIO()
    h = obs.configure_logging("json", "INFO", stream=buf)
    try:
        lg = logging.getLogger("biteme.test")
        with obs.scope(request_id="r1", task_id="t9", step_no=1, step="parse", tool="draft_log"):
            obs.event(lg, "step.finished", ms=12.5)
        line = json.loads(buf.getvalue().strip().splitlines()[-1])
        assert line["msg"] == "step.finished" and line["task_id"] == "t9" and line["step_id"] == "t9/1"
        assert line["request_id"] == "r1" and line["tool"] == "draft_log" and line["data"] == {"ms": 12.5}
    finally:
        logging.getLogger().removeHandler(h)


def test_trace_context_follows_into_provider_thread():
    seen = {}

    def fn():
        seen.update(obs.current())
        return 1
    with obs.scope(task_id="t2", step_no=3, step="read_page_1"):
        assert R.call_with_timeout("x", fn, 2) == 1
    assert seen["task_id"] == "t2" and seen["step_id"] == "t2/3"


def test_request_middleware_echoes_and_binds_request_id():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.add_middleware(obs.RequestContextMiddleware)

    @app.get("/x")
    def x():
        return obs.current()
    c = TestClient(app)
    r = c.get("/x", headers={"X-Request-Id": "abc-123"})
    assert r.headers["x-request-id"] == "abc-123" and r.json()["request_id"] == "abc-123"
    r2 = c.get("/x", headers={"X-Request-Id": "bad id; drop table"})
    assert r2.headers["x-request-id"] != "bad id; drop table" and len(r2.headers["x-request-id"]) == 32


# ---------------------------------------------------------------- rate limits
def test_rate_limit_parse_and_env_override(monkeypatch):
    assert ratelimit.parse("20/60, 400/86400") == [(20, 60), (400, 86400)]
    for bad in ("x/60", "5/0", "-1/60"):
        with pytest.raises(ValueError):
            ratelimit.parse(bad)
    monkeypatch.setenv("BITEME_RL_MENU_SCAN", "2/60")
    assert ratelimit.limits_for("menu_scan") == [(2, 60)]
    assert ratelimit.limits_for("unknown_bucket") == []


def test_ai_actions_are_real_actions_and_writes_are_not_limited():
    from app.domain.contracts import ACTIONS_BY_NAME
    assert set(ratelimit.AI_ACTIONS) <= set(ACTIONS_BY_NAME)
    for name in ratelimit.AI_ACTIONS:
        assert ACTIONS_BY_NAME[name].risk.value == "read"          # undo/confirm/delete are never throttled here
    assert set(ratelimit.AI_ACTIONS.values()) <= set(ratelimit.DEFAULTS)


def test_429_shape():
    r = ratelimit.Decision(False, "assistant", 20, 60, 0, 17).response()
    assert r.status_code == 429 and r.headers["retry-after"] == "17"
    body = json.loads(r.body)
    assert body["error"]["code"] == "rate_limited" and body["error"]["retryable"] is True
    assert body["error"]["details"] == {"bucket": "assistant", "limit": 20, "window_s": 60, "retry_after_s": 17}


def test_limiter_fails_open_when_db_is_down():
    def broken(**_):
        raise OSError("db down")
    assert ratelimit.RateLimiter(broken).check("u", "assistant").allowed


# ---------------------------------------------------------------- breakers
_GUARD_CALL = re.compile(r"""(?:guarded|guarded_iter|async_guard|breaker)\(\s*["']([a-z_]+)["']""")


def test_every_breaker_name_in_code_has_a_policy():
    names = set()
    for p in (BACKEND / "app").rglob("*.py"):
        names |= set(_GUARD_CALL.findall(p.read_text()))
    names.add("sarvam_managed_agent")             # via PROVIDER constant
    assert names, "no guarded calls found"
    assert names <= set(R.POLICIES), f"unknown breaker names: {names - set(R.POLICIES)}"


@pytest.mark.parametrize("module", ["sarvam_chat", "sarvam_decisions", "sarvam_docai", "sarvam_embeddings",
                                    "sarvam_managed_agents", "sarvam_stt", "sarvam_text", "sarvam_tts", "web_fetch"])
def test_every_external_provider_goes_through_a_breaker(module):
    src = (BACKEND / "app" / "providers" / f"{module}.py").read_text()
    assert re.search(r"\b(guarded|guarded_iter|async_guard|breaker)\(", src), f"{module} has no breaker"


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class HTTP503(Exception):
    status_code = 503


class HTTP400(Exception):
    status_code = 400


def test_breaker_lifecycle_open_fail_fast_half_open_probe_close(caplog):
    clk = Clock()
    b = R.CircuitBreaker("p", R.Policy(timeout=1, failure_threshold=3, reset_after=30), clock=clk)

    def boom():
        raise HTTP503()
    caplog.set_level(logging.INFO, logger="biteme.providers")
    for _ in range(3):
        with pytest.raises(HTTP503):
            b.call(boom)
    assert b.state == "open"
    assert any(r.getMessage() == "breaker.open" and r.data["provider"] == "p" for r in caplog.records)
    with pytest.raises(R.CircuitOpen) as e:
        b.call(lambda: 1)
    assert e.value.retryable and 0 < e.value.retry_after <= 30
    clk.t = 31
    assert b.call(lambda: "ok") == "ok" and b.state == "closed"       # the half-open probe succeeded
    assert any(r.getMessage() == "breaker.closed" for r in caplog.records)


def test_client_errors_do_not_trip_but_wrapped_timeouts_do():
    b = R.CircuitBreaker("q", R.Policy(timeout=1, failure_threshold=1, reset_after=30), clock=Clock())
    for _ in range(3):
        with pytest.raises(HTTP400):
            b.call(lambda: (_ for _ in ()).throw(HTTP400()))
    assert b.state == "closed"

    def wrapped():
        try:
            raise TimeoutError("sdk read timeout")
        except TimeoutError as e:
            raise R.ProviderError("q", "create session") from e
    with pytest.raises(R.ProviderError):
        b.call(wrapped)
    assert b.state == "open"


def test_guarded_iter_records_mid_stream_failure():
    R.reset_breakers()
    R.POLICIES["test_stream"] = R.Policy(timeout=1, failure_threshold=1, reset_after=60)
    try:
        def gen():
            yield 1
            raise ConnectionError("dropped")
        with pytest.raises(ConnectionError):
            list(R.guarded_iter("test_stream", gen))
        with pytest.raises(R.CircuitOpen):
            list(R.guarded_iter("test_stream", lambda: iter([1])))
    finally:
        R.POLICIES.pop("test_stream", None)
        R.reset_breakers()


def test_async_guard_fails_fast_when_open():
    R.reset_breakers()
    R.POLICIES["test_ws"] = R.Policy(timeout=1, failure_threshold=2, reset_after=60)

    async def connect_fail():
        async with R.async_guard("test_ws"):
            raise ConnectionError("refused")

    async def go():
        for _ in range(2):
            with pytest.raises(ConnectionError):
                await connect_fail()
        with pytest.raises(R.CircuitOpen):
            await connect_fail()
    try:
        asyncio.run(go())
        assert R.breaker_states()["test_ws"]["state"] == "open"
    finally:
        R.POLICIES.pop("test_ws", None)
        R.reset_breakers()


def test_tts_and_stt_fail_fast_without_connecting_when_open(monkeypatch):
    from app.providers import sarvam_stt, sarvam_tts
    R.reset_breakers()
    calls = []
    monkeypatch.setattr(sarvam_stt, "_ws_connect", lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError))
    monkeypatch.setattr(sarvam_tts, "_ws_connect", lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError))
    for name in ("sarvam_stt", "sarvam_tts"):
        b = R.breaker(name)
        b.state, b.opened_at = "open", R.time.monotonic()

    async def go():
        with pytest.raises(R.CircuitOpen):
            await sarvam_stt.SarvamRealtimeSTT(api_key="k").open()
        with pytest.raises(R.CircuitOpen):
            async for _ in sarvam_tts.SarvamStreamingTTS(api_key="k").stream("hi", language="en-IN", speaker="s",
                                                                              model="bulbul:v4-flash"):
                pass
    try:
        asyncio.run(go())
        assert calls == []
    finally:
        R.reset_breakers()


def test_managed_agent_session_create_trips_its_breaker():
    from app.providers.sarvam_managed_agents import PROVIDER, ManagedAgentsClient
    R.reset_breakers()

    class Sessions:
        def create(self):
            raise TimeoutError("sdk timeout")

    class Agent:
        sessions = Sessions()

    class SDK:
        class agents:                                          # noqa: N801
            @staticmethod
            def get(_):
                return Agent()
    cl = ManagedAgentsClient("agt", sdk=SDK())
    try:
        for _ in range(R.POLICIES[PROVIDER].failure_threshold):
            with pytest.raises(R.ProviderError):
                cl.start_session()
        assert R.breaker_states()[PROVIDER]["state"] == "open"
        with pytest.raises(R.CircuitOpen):
            cl.start_session()
    finally:
        R.reset_breakers()


# ---------------------------------------------------------------- usage + pricing
def test_cost_is_null_while_prices_are_unverified():
    ev = usage.UsageEvent(provider="sarvam_chat", operation="chat", model="sarvam-105b", input_tokens=1000,
                          output_tokens=100)
    assert usage.price_cost(ev) == (None, None)
    assert usage.pricing()["verified"] is False


def test_cost_with_a_price_table():
    table = {"currency": "INR", "prices": {
        "sarvam_chat:sarvam-105b": {"input_per_1k_tokens": 0.5, "output_per_1k_tokens": 2.0},
        "sarvam_tts:*": {"per_unit": 15.0, "unit": "chars", "per": 10000}}}
    chat = usage.UsageEvent(provider="sarvam_chat", operation="chat", model="sarvam-105b", input_tokens=2000,
                            output_tokens=500)
    assert usage.price_cost(chat, table) == (2.0, "INR")
    tts = usage.UsageEvent(provider="sarvam_tts", operation="tts", model="bulbul:v4-flash", units=1000, unit="chars")
    assert usage.price_cost(tts, table) == (1.5, "INR")
    other_unit = usage.UsageEvent(provider="sarvam_tts", operation="tts", units=3, unit="calls")
    assert usage.price_cost(other_unit, table) == (None, None)


def test_metered_chat_attributes_tokens_to_task_step_tool_and_user():
    from tests.b4_support import FakeChat
    usage._recent.clear()
    chat = usage.metered(FakeChat(default="hi"), "chat")
    assert usage.metered(chat, "chat") is chat                          # idempotent
    with usage.as_user("u-1"), obs.scope(task_id="t", task_kind="assistant_turn", step_no=2, step="model_1"):
        chat.complete(model="sarvam-105b-conversations", messages=[{"role": "user", "content": "x"}])
        with obs.scope(tool="recommend_meals"):
            chat.complete(model="sarvam-105b", messages=[])
    a, b = usage.recent()[-2:]
    assert (a.provider, a.input_tokens, a.output_tokens, a.unit) == ("sarvam_chat", 100, 20, "calls")
    assert (a.task_id, a.step_no, a.step_name, a.tool, a.user_id) == ("t", 2, "model_1", "model_1", "u-1")
    assert b.tool == "recommend_meals" and b.model == "sarvam-105b"


def test_metered_voice_providers_count_chars_and_audio_seconds():
    from evals.voice_support import FakeSTT, FakeTTS
    usage._recent.clear()
    tts, stt = usage.metered(FakeTTS(), "tts"), usage.metered(FakeSTT(), "stt")

    async def go():
        async for _ in tts.stream("Namaste, here are options.", language="hi-IN", speaker="s", model="bulbul:v4-flash"):
            pass
        sess = await stt.open(language="auto", sample_rate=16000)
        await sess.send_audio(b"\x00\x00" * 16000)                     # 1 s of 16-bit mono
        await sess.close()
    asyncio.run(go())
    t, s = usage.recent()[-2:]
    assert (t.provider, t.units, t.unit, t.tool) == ("sarvam_tts", 26, "chars", "voice.tts")
    assert (s.provider, s.units, s.unit) == ("sarvam_stt", 1.0, "audio_seconds")


def test_tool_scope_reaches_the_tool_pool_thread():
    """ActionTool runs actions in a thread pool; usage inside the action must still be attributed to the tool."""
    from contextlib import contextmanager

    import app.api.v3.runtime  # noqa: F401  (registers the action handlers)
    from app.assistant.tools import ActionTool, ToolContext
    usage._recent.clear()

    class Exec:
        def execute(self, c, **kw):
            usage.record("sarvam_chat", "chat", model="m", input_tokens=1, output_tokens=1)
            return {"result": {"ok": True}}

    @contextmanager
    def factory(**_):
        class C:
            def commit(self):
                pass
        yield C()
    ctx = ToolContext(user_id="u", task_id="t", step_no=3, call_id="c1", factory=factory, executor=Exec())
    with obs.scope(task_id="t", step_no=3, step="tools_1"):
        res = ActionTool("get_day").run(ctx, {})
    assert res.ok, res.error
    ev = usage.recent()[-1]
    assert ev.tool == "get_day" and ev.step_name == "tools_1" and ev.task_id == "t"


def test_metering_can_be_disabled(monkeypatch):
    from tests.b4_support import FakeChat
    monkeypatch.setenv("BITEME_USAGE_METERING", "0")
    svc = {"chat": FakeChat()}
    assert not isinstance(usage.meter_services(svc)["chat"], usage._Proxy)


# ---------------------------------------------------------------- privacy at the agent boundary
class _Agent:
    agent_version = "v"

    def __init__(self):
        self.sent = []

    def stream_turn(self, sid, text):
        self.sent.append(text)
        return iter([])

    def submit_tool_results(self, sid, rid, results):
        self.sent.append(results)
        return iter([])


def test_privacy_guard_blocks_identifiers_before_anything_is_sent():
    from app.services.research.guard import PrivacyGuardedAgent, PrivacyViolation
    inner = _Agent()
    g = PrivacyGuardedAgent(inner)
    g.stream_turn("s", json.dumps({"dish": "Veg kothu parotta", "portion": None, "region_key": "IN-KA-Bengaluru"}))
    g.stream_turn("s", json.dumps({"dish": "Veg kothu parotta", "portion": None, "region_key": None, "continue": True}))
    g.submit_tool_results("s", "r", [{"toolCallId": "1", "output": json.dumps({"dishes": [{"food_id": 12, "name": "Dal"}]})}])
    bad_turns = [json.dumps({"dish": "dal", "user_id": "x"}),
                 json.dumps({"dish": "dal for priya@example.com", "portion": None, "region_key": None}),
                 json.dumps({"dish": "dal", "portion": "call 98450 12345 67", "region_key": None}),
                 "free text, not a job"]
    for t in bad_turns:
        with pytest.raises(PrivacyViolation):
            g.stream_turn("s", t)
    with pytest.raises(PrivacyViolation):
        g.submit_tool_results("s", "r", [{"toolCallId": "2", "output": '{"owner": "3f2b6c1e-4d5a-4b6c-8d7e-9f0a1b2c3d4e"}'}])
    assert len(inner.sent) == 3 and g.violations == 5
    assert PrivacyViolation("x").code == "privacy_violation"


def test_runtime_installs_privacy_guard_and_meter_around_the_agent():
    from app.api.v3.runtime import _ops_services, _wrapped_by
    from app.services.research.guard import PrivacyGuardedAgent
    svc = {"research_agent": _Agent(), "usage_sink": None, "rate_limiter": None}
    _ops_services(svc, factory=None)
    a = svc["research_agent"]
    assert isinstance(a, usage.MeteredResearchAgent) and _wrapped_by(a, PrivacyGuardedAgent)
    _ops_services(svc, factory=None)                                   # idempotent: not double-wrapped
    assert svc["research_agent"] is a


def test_nutrition_agent_memory_view_is_empty():
    from app.services.personal.memory import nutrition_agent_view
    assert nutrition_agent_view() == {}


# ---------------------------------------------------------------- docs / config completeness
_ENV_LITERAL = re.compile(r"""["']((?:BITEME|SARVAM|SUPABASE|CRON|DATABASE|FOLLOWUP)_[A-Z0-9_]+)["']""")


def test_env_example_lists_every_variable_the_code_reads():
    used = set()
    for d in ("app", "evals", "scripts"):
        for p in (BACKEND / d).rglob("*.py"):
            used |= set(_ENV_LITERAL.findall(p.read_text()))
    example = (BACKEND / ".env.example").read_text()
    listed = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", example, re.M))
    missing = sorted(used - listed)
    assert not missing, f".env.example is missing: {missing}"


def test_readme_documents_how_to_run_everything():
    txt = (BACKEND / "README.md").read_text()
    for must in ("scripts.smoke_e2e", "evals.nightly", "verify_migrations", "pytest", "usage_report",
                 "app.workers.task_worker", "012_ops_hardening"):
        assert must in txt, must


def test_abandoned_step_scope_does_not_leak_after_gc():
    """Regression: a BaseException escaping a step left the step scope un-exited; a generator-based manager then
    reset the context at GC time and leaked task ids into the next code on that thread."""
    import gc
    with obs.scope(task_id="tx", task_kind="resolve_dish"):
        s = obs.scope(step_no=1, step="research")
        s.__enter__()
    del s
    gc.collect()
    assert obs.current() == {}
