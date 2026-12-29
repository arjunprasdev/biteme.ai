"""End-to-end smoke test on a FRESH project (B9 acceptance).

    # local plain Postgres (+pgvector): create a throwaway database, apply shim + v1 baseline + 006–012, run, drop
    python -m scripts.smoke_e2e --admin-dsn postgresql://postgres@localhost/postgres --with-shim \
        --v1-dir tests/db/v1_baseline [--keep] [--report smoke.json]

    # a fresh Supabase project / branch (public schema empty; v1 001–005 live in supabase/migrations after merge)
    python -m scripts.smoke_e2e --dsn "$FRESH_PROJECT_DB_URL" [--v1-dir path/to/v1/migrations]

What it does — over REAL HTTP/WebSocket against the app served by uvicorn on 127.0.0.1 (in-process, so the
runtime and its background worker + dispatcher threads are the production code paths):
   1 migrations 001→012 on the fresh DB, schema contract checked     12 voice WS: start → typed utterance → trace
   2 seeds (rules, trusted domains, demo catalog, research fixtures)  13 per-user rate limit → 429 + Retry-After
   3 /health, X-Request-Id, GET /api/actions                          14 research agent: provisional value, task,
   4 PUT /api/me/location (consented GPS → IN-KA-Bengaluru)              privacy: NOTHING user-identifying sent
   5 resolve_nutrition (provenance + place-aware source chip)         15 retention via POST /internal/dispatch
   6 recommend_meals → combos, tiers; choose_dish + undo              16 ai_usage rows per task/step/tool
   7 draft_log → SSE until finished → confirm_log → get_day → undo    17 JSON logs carry request/task/step ids
   8 remember_preference → GET /api/memory → next reco honours it     18 breaker states on /health
   9 home picks: missing → task → fresh                               19 nightly evals → every suite in eval_runs
  10 assistant turn streamed as SSE                                    (offline gate: reco_rules + voice)
  11 menu scan (typed menu) → menu_items_review card

Providers: without SARVAM_API_KEY (or with --offline) the Sarvam providers are the OFFLINE FAKES used by the
eval suites (scripted chat, fake TTS/STT/translator, scripted research agent) — this proves our wiring, not
Sarvam. With a key and --live the default (real) providers are used, and the research/privacy step is skipped
unless BITEME_RESEARCH_AGENT_ID is set. Auth: the debug-user header (BITEME_ENV=test) — v1's Supabase JWT
dependency replaces it at merge (deps.current_user_id), so run this against staging, never production.
Exit code 0 only if every step passed. Results (+ timings) are printed and optionally written as JSON.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import sys
import threading
import time
import traceback
import uuid
from dataclasses import replace
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

BLR = (12.9716, 77.5946)
ASSISTANT_TEXT = "what should I eat for dinner tonight"


# ---------------------------------------------------------------- tiny test harness
class Smoke:
    def __init__(self):
        self.results: list[dict] = []
        self.ctx: dict = {}

    def step(self, name: str):
        def deco(fn):
            t0 = time.perf_counter()
            try:
                detail = fn() or {}
                ok = True
            except Exception as e:                       # noqa: BLE001
                ok, detail = False, {"error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc(limit=4)[-1500:]}
            ms = round((time.perf_counter() - t0) * 1000, 1)
            self.results.append({"step": name, "ok": ok, "ms": ms, **({"detail": detail} if detail else {})})
            print(f"{'PASS' if ok else 'FAIL'}  {name:<58} {ms:>8} ms" + ("" if ok else f"   {detail.get('error')}"),
                  flush=True)
            return fn
        return deco


def check(cond, msg="check failed"):
    if not cond:
        raise AssertionError(msg)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------------------------------------------------------------- database
def fresh_database(a) -> tuple[str, str | None]:
    """Returns (dsn, created_db_name)."""
    if a.dsn:
        with psycopg.connect(a.dsn) as c:
            n = c.execute("""select count(*) from information_schema.tables where table_schema = 'public'""").fetchone()[0]
        if n and not a.reset:
            sys.exit(f"--dsn is not a fresh project ({n} tables in public); use an empty DB or --reset (throwaway!)")
        if a.reset:
            with psycopg.connect(a.dsn, autocommit=True) as c:
                c.execute("drop schema if exists public cascade; create schema public;")
                if a.with_shim:
                    c.execute("drop schema if exists auth cascade; drop schema if exists storage cascade;")
        return a.dsn, None
    name = f"biteme_smoke_{int(time.time())}_{secrets.token_hex(2)}"
    with psycopg.connect(a.admin_dsn, autocommit=True) as c:
        c.execute(f'create database "{name}"')
    base = psycopg.conninfo.conninfo_to_dict(a.admin_dsn)
    base["dbname"] = name
    return psycopg.conninfo.make_conninfo(**base), name


def drop_database(admin_dsn: str, name: str) -> None:
    with psycopg.connect(admin_dsn, autocommit=True) as c:
        c.execute("""select pg_terminate_backend(pid) from pg_stat_activity
                      where datname = %s and pid <> pg_backend_pid()""", (name,))
        c.execute(f'drop database if exists "{name}"')


def migrate(dsn: str, a) -> dict:
    from scripts.verify_migrations import EXPECTED_TABLES, SHIM, apply, migration_files
    files = migration_files(Path(a.v1_dir) if a.v1_dir else None)
    with psycopg.connect(dsn) as c:
        if a.with_shim:
            c.execute(SHIM.read_text())
            c.commit()
        apply(c, files, a.with_shim)
        have = {r[0] for r in c.execute("select table_name from information_schema.tables where table_schema='public'")}
    missing = [t for t in EXPECTED_TABLES if t not in have]
    check(not missing, f"missing tables after migrations: {missing}")
    return {"files": [f.name for f in files], "tables": len(have)}


def seed(dsn: str) -> dict:
    from evals.catalog_fixture import seed_catalog
    from scripts.seed_rules import seed as seed_rules
    from tests.b6_support import seed_committed as seed_research
    with psycopg.connect(dsn) as c:
        seed_rules(c)
        seed_catalog(c)
        c.commit()
    seed_research(dsn)                               # trusted domains + ingredients the research fixtures use
    with psycopg.connect(dsn) as c:
        n = c.execute("select count(*) from public.foods").fetchone()[0]
    return {"foods": n}


def make_user(dsn: str) -> dict:
    uid = uuid.uuid4()
    email = f"smoke.{uid.hex[:8]}@example.com"
    name = f"Smoke Tester {uid.hex[:4]}"
    with psycopg.connect(dsn) as c:
        c.execute("insert into auth.users (id, email) values (%s, %s)", (uid, email))
        c.execute("""insert into public.profiles (user_id, display_name, diet_pref, region_state, preferred_language,
                                                 birth_year, sex, height_cm, weight_kg)
                     values (%s, %s, 'veg', 'KA', 'en-IN', 1990, 'female', 162, 61)""", (uid, name))
        c.execute("insert into public.goals (user_id, type, targets) values (%s, 'lose_weight', %s)",
                  (uid, Jsonb({"kcal": 1900, "protein_g": 80, "carbs_g": 230, "fat_g": 60})))
    return {"id": uid, "email": email, "name": name}


# ---------------------------------------------------------------- providers
class RecordingAgent:
    """Records EVERYTHING sent to the (fake) hosted agent — the privacy assertion reads it."""

    def __init__(self, inner):
        self._inner, self.sent = inner, []

    def __getattr__(self, n):
        return getattr(self._inner, n)

    def stream_turn(self, session_id, text):
        self.sent.append({"op": "stream_turn", "payload": text})
        return self._inner.stream_turn(session_id, text)

    def submit_tool_results(self, session_id, request_id, results):
        self.sent.append({"op": "submit_tool_results", "payload": json.dumps(results, default=str)})
        return self._inner.submit_tool_results(session_id, request_id, results)


def offline_services() -> dict:
    from evals.voice_support import FakeSTT, FakeTranslator, FakeTTS
    from tests.b4_support import FakeChat
    from tests.b6_support import KOTHU, FakeFetcher, FakeResearchAgent
    from app.voice.acks import AckStore
    from app.voice.session import VoiceSettings
    tts, tr = FakeTTS(), FakeTranslator({})
    class AnyDish(dict):          # the scripted fake "researches" every dish with one synthetic recipe (smoke DB only)
        def get(self, k, d=None):
            return KOTHU
    agent = RecordingAgent(FakeResearchAgent(AnyDish()))
    return {"chat": FakeChat(default="Here are a few balanced options for you."), "reco_critic": None,
            "translator": tr, "tts": tts, "stt": FakeSTT(), "docai": None, "image_store": None,
            "ack_store": AckStore(tts, tr, cache_dir=str(BACKEND / ".voice_acks_smoke")),
            "voice_settings": VoiceSettings(poll_s=0.02, speech_wait_s=15),
            "research_agent": agent, "page_fetcher": FakeFetcher({}), "ip_geo": None, "_recorder": agent}


# ---------------------------------------------------------------- HTTP helpers
def sse_until(client, url, headers, *, until=("task.finished", "task.failed", "waiting_user"), timeout=30.0) -> list[dict]:
    """Reads SSE (reconnecting with Last-Event-ID when the server closes the stream) until a terminal event."""
    events, last, deadline = [], None, time.monotonic() + timeout
    while time.monotonic() < deadline:
        h = dict(headers)
        if last is not None:
            h["Last-Event-ID"] = str(last)
        with client.stream("GET", url, headers=h, timeout=timeout) as r:
            check(r.status_code == 200, f"SSE {url} → {r.status_code}")
            block: dict = {}
            for line in r.iter_lines():
                if line == "":
                    if "data" in block:
                        env = json.loads(block["data"])
                        events.append(env)
                        last = env.get("seq", last)
                        if env["type"] in until:
                            return events
                    block = {}
                    continue
                if line.startswith(":") or ": " not in line:
                    continue
                k, v = line.split(": ", 1)
                block[k] = v
    raise AssertionError(f"no terminal event on {url} within {timeout}s; got {[e['type'] for e in events]}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dsn", help="a FRESH (empty) project database")
    g.add_argument("--admin-dsn", help="server DSN; a throwaway database is created and dropped")
    ap.add_argument("--with-shim", action="store_true", help="plain Postgres: add the Supabase stand-ins")
    ap.add_argument("--v1-dir", help="directory with v1 migrations 001–005")
    ap.add_argument("--reset", action="store_true", help="wipe --dsn first (THROWAWAY databases only)")
    ap.add_argument("--keep", action="store_true", help="keep the created database")
    ap.add_argument("--live", action="store_true", help="use real Sarvam providers (needs SARVAM_API_KEY)")
    ap.add_argument("--skip-evals", action="store_true")
    ap.add_argument("--report", type=Path)
    a = ap.parse_args(argv)
    live = bool(a.live and os.environ.get("SARVAM_API_KEY"))
    if a.live and not live:
        sys.exit("--live needs SARVAM_API_KEY")

    # environment for the app under test (set BEFORE importing settings-dependent modules)
    cron = secrets.token_hex(16)
    log_path = Path(os.environ.get("BITEME_SMOKE_LOG", str(BACKEND / "smoke_e2e.log.jsonl")))
    os.environ.update({"BITEME_ENV": "test", "CRON_SECRET": cron, "BITEME_RL_MENU_SCAN": "2/60",
                       "BITEME_RETENTION_INTERVAL_MINUTES": "0", "BITEME_LOG_FORMAT": "json",
                       "BITEME_RESEARCH_NIGHTLY": "0"})
    sm = Smoke()
    dsn, created = None, None
    server = rt = None
    try:
        dsn, created = fresh_database(a)
        print(f"database: {created or 'given --dsn'}   providers: {'LIVE Sarvam' if live else 'offline fakes'}")

        @sm.step("1 migrations 001→012 on a fresh database")
        def _():
            return migrate(dsn, a)

        @sm.step("2 seeds: rules, demo catalog, research fixtures")
        def _():
            return seed(dsn)

        user = make_user(dsn)
        H = {"X-Debug-User-Id": str(user["id"])}

        def K():
            return {**H, "Idempotency-Key": uuid.uuid4().hex}

        # ---------------- start the app (real HTTP on a socket)
        import httpx
        import uvicorn

        from app.api.v3.runtime import build_runtime
        from app.api.v3.standalone import create_app
        from app.core import obs, usage
        from app.core.settings_v3 import get_settings
        log_fh = log_path.open("w", encoding="utf-8")
        obs.configure_logging("json", "INFO", stream=log_fh)
        get_settings.cache_clear()
        s = replace(get_settings(), database_url=dsn, env="test", inproc_worker=True, worker_poll_seconds=0.05,
                    dispatch_interval_seconds=1.0, sse_poll_seconds=0.05, sse_max_seconds=10)
        svc = {} if live else offline_services()
        recorder = svc.pop("_recorder", None)
        rt = build_runtime(s, dsn=dsn, services=svc)
        t_pin = (int(time.time() // 3600) * 3600) + 1830.0          # rate-limit clock pinned mid-window so a
        rt.services["rate_limiter"].clock = lambda: t_pin          # minute boundary cannot reset step 13's count
        app = create_app(rt)
        port = free_port()
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on"))
        th = threading.Thread(target=server.run, daemon=True, name="smoke-uvicorn")
        th.start()
        t_up = time.monotonic()
        while not server.started and time.monotonic() - t_up < 15:
            time.sleep(0.05)
        check(server.started, "server did not start")
        base = f"http://127.0.0.1:{port}"
        cl = httpx.Client(base_url=base, timeout=30)

        def act(name, args, ok=200):
            r = cl.post(f"/api/actions/{name}", json=args, headers=K())
            check(r.status_code == ok, f"{name} → {r.status_code} {r.text[:300]}")
            return r.json()

        @sm.step("3 /health, X-Request-Id echo, action schemas")
        def _():
            r = cl.get("/health", headers={"X-Request-Id": "smoke-req-1"})
            check(r.status_code == 200 and r.json()["ok"], "health")
            check(r.headers.get("x-request-id") == "smoke-req-1", "request id not echoed")
            acts = cl.get("/api/actions", headers=H).json()["actions"]
            check(len(acts) >= 25, f"only {len(acts)} actions")
            check(cl.get("/api/tasks/active").status_code == 401, "unauthenticated request must be 401")
            return {"actions": len(acts)}

        @sm.step("4 location: consented GPS → IN-KA-Bengaluru (rounded)")
        def _():
            r = cl.put("/api/me/location", json={"consent": "gps", "lat": BLR[0], "lon": BLR[1]}, headers=H)
            check(r.status_code == 200, r.text)
            loc = r.json()["location"]
            check(loc["region_key"] == "IN-KA-Bengaluru", loc)
            return {"region_key": loc["region_key"], "source": loc["source"]}

        @sm.step("5 resolve_nutrition: provenance + source chip")
        def _():
            res = act("resolve_nutrition", {"dish": "Masala dosa"})["result"]
            n = res["nutrition"]
            check(n["kcal"] > 0 and n["provenance"], n)
            return {"kcal": n["kcal"], "provenance": n["provenance"], "chip": (res.get("card") or {}).get("label")}

        @sm.step("6 recommend_meals → ordered combos; choose_dish + undo")
        def _():
            out = act("recommend_meals", {"context": "home", "slot": "dinner"})
            card = out["result"]["card"]
            items = card["items"]
            check(len(items) >= 3, f"{len(items)} items")
            check(all(len(i["components"]) >= 1 for i in items), "item without components")
            order = {"best": 0, "better": 1, "good": 2}
            tiers = [order[i["tier"]] for i in items]
            check(tiers == sorted(tiers), f"tiers not best→better→good: {tiers}")
            ch = act("choose_dish", {"session_id": card["session_id"], "reco_item_id": items[0]["reco_item_id"]})
            check(ch.get("undo"), "choose_dish has no undo card")
            u = cl.post(f"/api/actions/{ch['action_id']}/undo", headers=H)
            check(u.status_code == 200, u.text)
            sm.ctx["first_titles"] = [i["title"] for i in items]
            return {"items": len(items), "first": items[0]["title"], "tier": items[0]["tier"]}

        @sm.step("7 draft_log → SSE → confirm_log → get_day → undo")
        def _():
            d = act("draft_log", {"text": "2 idli and sambar", "slot": "breakfast"})["result"]
            ev = sse_until(cl, f"/api/tasks/{d['task_id']}/events", H)
            check(ev[-1]["type"] == "task.finished", [e["type"] for e in ev])
            c = act("confirm_log", {"draft_id": d["task_id"]})
            check(c.get("undo"), "confirm_log without undo")
            day = act("get_day", {})["result"]
            kcal = ((day.get("card") or day).get("totals") or {}).get("kcal")
            check(kcal and kcal > 0, f"day totals {day}")
            u = cl.post(f"/api/actions/{c['action_id']}/undo", headers=H)
            check(u.status_code == 200, u.text)
            day2 = act("get_day", {})["result"]
            kcal2 = ((day2.get("card") or day2).get("totals") or {}).get("kcal") or 0
            check(kcal2 < kcal, f"undo did not remove the meal ({kcal} → {kcal2})")
            return {"events": [e["type"] for e in ev], "kcal_logged": kcal}

        @sm.step("8 memory: remember → GET /api/memory → next reco honours it")
        def _():
            r = act("remember_preference", {"fact": "I don't eat paneer"})
            check(r["result"]["facts"][0]["fact_key"] == "dislike:paneer", r)
            facts = cl.get("/api/memory", headers=H).json()["facts"]
            check(any(f["fact_key"] == "dislike:paneer" for f in facts), facts)
            act("remember_preference", {"fact": "I'm allergic to peanuts"})
            items = act("recommend_meals", {"context": "home", "slot": "dinner"})["result"]["card"]["items"]
            comps = [c["name"].lower() for i in items for c in i["components"]]
            check(not any("paneer" in c for c in comps), f"paneer still recommended: {comps}")
            return {"facts": len(facts)}

        @sm.step("9 home picks: missing → precompute task → fresh")
        def _():
            r = cl.get("/api/home-picks?slot=lunch", headers=H).json()
            if r["status"] != "fresh":
                check(r.get("task_id"), r)
                sse_until(cl, f"/api/tasks/{r['task_id']}/events", H)
                r = cl.get("/api/home-picks?slot=lunch", headers=H).json()
            check(r["status"] == "fresh", r["status"])
            return {"status": r["status"], "served_ms": r.get("served_ms")}

        @sm.step("10 assistant turn streamed as SSE")
        def _():
            evs = []
            with cl.stream("POST", "/api/assistant/turn", json={"text": ASSISTANT_TEXT}, headers=K()) as r:
                check(r.status_code == 200, r.status_code)
                tid = r.headers.get("x-task-id")
                for line in r.iter_lines():
                    if line.startswith("data: "):
                        e = json.loads(line[6:])
                        evs.append(e["type"])
                        if e["type"] in ("task.finished", "task.failed"):
                            break
            if not evs or evs[-1] not in ("task.finished", "task.failed"):
                tail = sse_until(cl, f"/api/tasks/{tid}/events", H)
                evs += [e["type"] for e in tail]
            check(evs[-1] == "task.finished", evs)
            return {"events": evs}

        @sm.step("11 menu scan (typed menu) → menu_items_review card")
        def _():
            st = act("start_menu_review", {"text": "Paneer tikka (320 kcal) 280\nIdli sambar 90\nMasala dosa 120",
                                           "restaurant_name": "Smoke Cafe"})["result"]
            ev = sse_until(cl, f"/api/tasks/{st['task_id']}/events", H)
            # the review parks the task in waiting_user with the items card (user confirms the items next)
            cards = [e["data"]["card"] for e in ev if e["type"] in ("card", "waiting_user") and e["data"].get("card")]
            review = [c for c in cards if c.get("card") == "menu_items_review"]
            check(review and review[-1]["items"], [e["type"] for e in ev])
            return {"events": [e["type"] for e in ev], "items": len(review[-1]["items"])}

        @sm.step("12 voice WS: start → typed utterance → reply + voice.trace")
        def _():
            from websockets.sync.client import connect
            msgs = []
            with connect(f"ws://127.0.0.1:{port}/api/voice/stream?debug_user_id={user['id']}", open_timeout=10) as ws:
                ws.send(json.dumps({"type": "start", "language": "en-IN"}))
                ws.send(json.dumps({"type": "text", "text": "suggest a light dinner"}))
                deadline = time.monotonic() + 25
                while time.monotonic() < deadline:
                    m = ws.recv(timeout=max(0.1, deadline - time.monotonic()))
                    if isinstance(m, bytes):
                        msgs.append("<audio>")
                        continue
                    t = json.loads(m).get("type")
                    msgs.append(t)
                    if t == "voice.trace":
                        break
                ws.send(json.dumps({"type": "stop"}))
            check("voice.ready" in msgs and "voice.trace" in msgs, msgs)
            return {"messages": len(msgs), "audio_frames": msgs.count("<audio>")}

        @sm.step("13 rate limit (menu_scan 2/60) → 429 + Retry-After")
        def _():
            codes, ra = [], None
            for i in range(3):
                r = cl.post("/api/actions/start_menu_review", json={"text": f"Idli {i} 60"}, headers=K())
                codes.append(r.status_code)
                if r.status_code == 429:
                    ra = r.headers.get("retry-after")
                    check(r.json()["error"]["code"] == "rate_limited", r.text)
            check(429 in codes and ra and int(ra) >= 1, f"codes {codes}")
            return {"codes": codes, "retry_after": ra}

        @sm.step("14 research agent: provisional now, researched later, no PII sent")
        def _():
            if recorder is None:
                return {"skipped": "live mode without a recordable agent"}
            res = act("resolve_nutrition", {"dish": "Veg kothu parotta"})["result"]
            check(res["nutrition"]["status"] == "provisional", res["nutrition"])
            up = res.get("upgrade") or {}
            check(up.get("task_id"), f"no research task: {up}")
            ev = sse_until(cl, f"/api/tasks/{up['task_id']}/events", H, timeout=40)
            sent = json.dumps(recorder.sent, default=str)
            forbidden = [str(user["id"]), user["id"].hex, user["email"], user["name"], "12.97", "77.59",
                         "allergic", ASSISTANT_TEXT, "Smoke Tester"]
            leaks = [f for f in forbidden if f.lower() in sent.lower()]
            check(recorder.sent, "nothing was sent to the agent")
            check(not leaks, f"user data sent to the hosted agent: {leaks}")
            guard = rt.services["research_agent"]
            while guard is not None and not hasattr(guard, "violations"):
                guard = getattr(guard, "__wrapped__", None)
            jobs = [json.loads(x["payload"]) for x in recorder.sent if x["op"] == "stream_turn"]
            check(all(set(j) <= {"dish", "portion", "region_key", "continue"} for j in jobs), jobs)
            return {"payloads_sent": len(recorder.sent), "job_keys": sorted({k for j in jobs for k in j}),
                    "task_end": ev[-1]["type"], "guard_violations": getattr(guard, "violations", None)}

        @sm.step("15 retention via POST /internal/dispatch")
        def _():
            with psycopg.connect(dsn) as c:
                cid = c.execute("""insert into public.conversation_state (user_id, channel, expires_at)
                                   values (%s, 'text', now() - interval '3 hours') returning id""",
                                (user["id"],)).fetchone()[0]
                tid = c.execute("""insert into public.ai_tasks (kind, user_id, status, finished_at, expires_at)
                                   values ('log_draft', %s, 'succeeded', now() - interval '9 days', now() + interval '1 day')
                                   returning id""", (user["id"],)).fetchone()[0]
                c.execute("""insert into public.ai_task_events (task_id, user_id, seq, type, created_at)
                             values (%s, %s, 1, 'task.started', now() - interval '9 days')""", (tid, user["id"]))
                c.execute("""insert into public.ai_usage (provider, operation, created_at)
                             values ('smoke', 'old', now() - interval '120 days')""")
            r = cl.post("/internal/dispatch", headers={"x-cron-secret": cron})
            check(r.status_code == 200, r.text)
            check(cl.post("/internal/dispatch", headers={"x-cron-secret": "wrong"}).status_code == 403, "bad secret")
            time.sleep(0.2)
            with psycopg.connect(dsn) as c:
                left = c.execute("""select (select count(*) from public.conversation_state where id = %s),
                                           (select count(*) from public.ai_task_events where task_id = %s),
                                           (select count(*) from public.ai_usage where provider = 'smoke')""",
                                 (cid, tid)).fetchone()
            check(left == (0, 0, 0), f"rows left after retention: {left}")
            return {"dispatch": r.json().get("retention")}

        @sm.step("16 ai_usage rows per task / step / tool")
        def _():
            sink = rt.services.get("usage_sink")
            check(sink is not None and sink.flush(15), "usage sink did not drain")
            with psycopg.connect(dsn, row_factory=dict_row) as c:
                rows = usage.summary(c, since_hours=1, group=("tool", "provider"))
                attributed = c.execute("""select count(*) as n from public.ai_usage
                                           where task_id is not null and tool is not null""").fetchone()["n"]
                by_user = c.execute("select count(*) as n from public.ai_usage where user_id = %s",
                                    (user["id"],)).fetchone()["n"]
            check(rows and attributed > 0 and by_user > 0, f"usage rows {rows}")
            return {"by_tool": [{k: (float(v) if hasattr(v, "is_finite") else v) for k, v in r.items()
                                 if k in ("tool", "provider", "calls", "input_tokens", "output_tokens", "units", "unit",
                                          "cost")} for r in rows],
                    "attributed_rows": attributed}

        @sm.step("17 JSON logs carry request / task / step ids")
        def _():
            log_fh.flush()
            lines = [json.loads(l) for l in log_path.read_text(encoding="utf-8").splitlines() if l.startswith("{")]
            steps = [l for l in lines if l.get("msg") == "step.finished"]
            check(steps and all(l.get("task_id") and l.get("step_id") and l.get("step") for l in steps),
                  "step.finished lines without ids")
            check(any(l.get("request_id") for l in lines), "no request_id in any log line")
            leak = [l for l in lines if str(user["id"]) in json.dumps(l) or user["email"] in json.dumps(l)]
            check(not leak, f"user id/email found in {len(leak)} log lines")
            return {"lines": len(lines), "step_lines": len(steps)}

        @sm.step("18 breaker states on /health")
        def _():
            h = cl.get("/health").json()
            check(isinstance(h["providers"], dict), h)
            check(all(v["state"] == "closed" for v in h["providers"].values()), h["providers"])
            return {"providers": h["providers"], "usage_sink": h.get("usage_sink")}

        if not a.skip_evals:
            @sm.step("19 nightly evals → every suite recorded in eval_runs")
            def _():
                from evals.nightly import ALL, run as run_evals
                out = run_evals(dsn, list(ALL), ["reco_rules", "voice"], live=live)
                with psycopg.connect(dsn, row_factory=dict_row) as c:
                    rec = {r["suite"]: r["passed"] for r in
                           c.execute("select distinct on (suite) suite, passed from public.eval_runs "
                                     "order by suite, created_at desc").fetchall()}
                check(set(ALL) | {"nightly"} <= set(rec), f"suites recorded: {sorted(rec)}")
                check(out["passed"], f"gate failed: {out['suites']}")
                return {"suites": out["suites"], "recorded": rec}
    finally:
        if server is not None:
            server.should_exit = True
            time.sleep(0.5)
        if rt is not None:
            rt.stop_background()
        if created and not a.keep:
            try:
                drop_database(a.admin_dsn, created)
            except Exception as e:                       # noqa: BLE001
                print(f"(could not drop {created}: {e})")
    ok = bool(sm.results) and all(r["ok"] for r in sm.results)
    summary = {"passed": ok, "providers": "live" if live else "offline-fakes", "database": created or "given",
               "steps": sm.results, "log_file": str(log_path)}
    print(f"\nSMOKE {'PASSED' if ok else 'FAILED'}: {sum(r['ok'] for r in sm.results)}/{len(sm.results)} steps")
    if a.report:
        a.report.write_text(json.dumps(summary, indent=1, default=str))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
