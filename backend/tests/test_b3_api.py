"""HTTP layer: actions with Idempotency-Key, undo route, confirmation, tasks/active, SSE replay, dispatch."""
import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.api.v3.runtime import build_runtime
from app.api.v3.standalone import create_app
from app.core.settings_v3 import get_settings
from tests.b3_support import FakeResolver


class FakePush:
    def __init__(self):
        self.sent = []

    def send(self, sub, payload):
        self.sent.append((sub["endpoint"], payload))


@pytest.fixture
def api(migrated_dsn, monkeypatch):
    monkeypatch.setenv("BITEME_ENV", "test")
    monkeypatch.setenv("CRON_SECRET", "s3cret")
    get_settings.cache_clear()
    s = replace(get_settings(), inproc_worker=False, sse_poll_seconds=0.05, sse_max_seconds=5)
    push = FakePush()
    rebuilt = []
    rt = build_runtime(s, dsn=migrated_dsn, services={"resolver_factory": FakeResolver, "push_client": push,
                                                      "habit_rebuild": lambda c, u: rebuilt.append(u)})
    client = TestClient(create_app(rt))
    yield client, rt, push, rebuilt
    get_settings.cache_clear()


def H(user, key=None, **extra):
    h = {"X-Debug-User-Id": str(user)}
    if key:
        h["Idempotency-Key"] = key
    h.update(extra)
    return h


def parse_sse(text: str) -> list[dict]:
    out = []
    for block in text.split("\n\n"):
        lines = dict(l.split(": ", 1) for l in block.splitlines() if l and not l.startswith(":") and ": " in l)
        if "data" in lines:
            out.append({"id": int(lines["id"]), "event": lines["event"], "data": json.loads(lines["data"])})
    return out


def test_auth_required(api):
    client, *_ = api
    assert client.get("/api/tasks/active").status_code == 401


def test_double_post_same_key_creates_one_log(api, cuser):
    client, rt, *_ = api
    d = client.post("/api/actions/draft_log", json={"text": "dal and rice"}, headers=H(cuser)).json()
    draft_id = d["result"]["draft_id"]
    r1 = client.post("/api/actions/confirm_log", json={"draft_id": draft_id}, headers=H(cuser, "dbl-1"))
    r2 = client.post("/api/actions/confirm_log", json={"draft_id": draft_id}, headers=H(cuser, "dbl-1"))
    assert r1.status_code == r2.status_code == 200
    assert r2.json()["replayed"] and r1.json()["result"]["meal_id"] == r2.json()["result"]["meal_id"]
    with rt.factory() as c:
        assert c.execute("select count(*) n from public.meal_logs where user_id = %s", (cuser,)).fetchone()["n"] == 1
        assert c.execute("select count(*) n from public.action_log where user_id = %s", (cuser,)).fetchone()["n"] == 1
    # undo via the route; double tap replays (default key undo:<id>)
    aid = r1.json()["action_id"]
    u1 = client.post(f"/api/actions/{aid}/undo", headers=H(cuser))
    u2 = client.post(f"/api/actions/{aid}/undo", headers=H(cuser))
    assert u1.status_code == 200 and u2.status_code == 200 and u2.json()["replayed"]
    assert u1.json()["result"]["day"]["totals"]["kcal"] == 0


def test_error_shapes(api, cuser):
    client, *_ = api
    assert client.post("/api/actions/nope", json={}, headers=H(cuser, "k")).status_code == 404
    r = client.post("/api/actions/delete_meal", json={"meal_id": "x"}, headers=H(cuser, "k"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_args"
    r = client.post("/api/actions/delete_history", json={}, headers=H(cuser, "k"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "needs_confirmation"
    r = client.post("/api/actions/delete_history", json={}, headers=H(cuser, "k", **{"X-Confirm": "true"}))
    assert r.status_code == 200
    r = client.post("/api/actions/delete_account_data", json={}, headers=H(cuser, "k2", **{"X-Confirm": "true"}))
    assert r.status_code == 501 and r.json()["error"]["details"]["phase"] == "B9"     # B8 implemented recall
    assert client.post("/api/actions/get_day", json={}, headers=H(cuser, **{"X-Action-Channel": "bad"})).status_code == 400
    names = {a["name"] for a in client.get("/api/actions", headers=H(cuser)).json()["actions"]}
    assert "confirm_log" in names and "undo" in names


def test_menu_text_review_resume_and_sse_replay(api, cuser):
    client, rt, *_ = api
    st = client.post("/api/actions/start_menu_review", json={"text": "Paneer tikka (320 kcal) 280\nIdli 60"},
                     headers=H(cuser, "menu-1")).json()["result"]
    again = client.post("/api/actions/start_menu_review", json={"text": "Paneer tikka (320 kcal) 280\nIdli 60"},
                        headers=H(cuser, "menu-1")).json()["result"]
    assert again["task_id"] == st["task_id"]                 # idempotent start
    tid = st["task_id"]
    rt.runner.work_once(["menu_review"])
    act = client.get("/api/tasks/active", headers=H(cuser)).json()["tasks"]
    t = next(x for x in act if x["task_id"] == tid)
    assert t["status"] == "waiting_user" and t["waiting"]["card"]["card"] == "menu_items_review"
    items = t["waiting"]["card"]["items"]
    assert [i["name"] for i in items] == ["Paneer tikka", "Idli"] and items[0]["declared_kcal"] == 320

    full = parse_sse(client.get(f"/api/tasks/{tid}/events", headers=H(cuser)).text)
    assert [e["id"] for e in full] == list(range(1, len(full) + 1)) and full[-1]["event"] == "waiting_user"
    assert all(e["data"]["task_id"] == tid and e["data"]["v"] == 1 for e in full)
    # replay from Last-Event-ID: only later events, no duplicates
    part = parse_sse(client.get(f"/api/tasks/{tid}/events", headers=H(cuser, **{"Last-Event-ID": "2"})).text)
    assert [e["id"] for e in part] == [e["id"] for e in full if e["id"] > 2]

    edited = [{**items[0], "name": "Paneer tikka (half)"}, items[1], {"page_no": 1, "name": "Filter coffee"}]
    v = client.post("/api/actions/verify_menu", json={"scan_id": st["scan_id"], "items": edited}, headers=H(cuser))
    assert v.status_code == 200 and v.json()["result"]["status"] == "queued"
    assert client.post("/api/actions/verify_menu", json={"scan_id": st["scan_id"], "items": edited},
                       headers=H(cuser)).json()["error"]["code"] == "not_waiting_for_review"
    rt.runner.work_once(["menu_review"])
    last = full[-1]["id"]
    rest = parse_sse(client.get(f"/api/tasks/{tid}/events?after={last}", headers=H(cuser)).text)
    assert rest[0]["id"] == last + 1 and rest[-1]["event"] == "task.finished"
    assert {e["data"]["data"].get("name") for e in rest if e["event"] == "step.started"} == {"review", "match", "rank"}
    done = client.get(f"/api/tasks/{tid}", headers=H(cuser)).json()
    names = [i["name"] for i in done["result"]["items"]]
    assert names == ["Paneer tikka (half)", "Idli", "Filter coffee"]
    assert done["result"]["items"][0]["nutrition"]["provenance"] == "declared"     # printed kcal wins
    with rt.factory() as c:
        assert c.execute("select status from public.menu_scans where id = %s", (st["scan_id"],)).fetchone()["status"] == "done"


def test_cancel_route_and_resume_conflict(api, cuser):
    client, rt, *_ = api
    st = client.post("/api/actions/start_menu_review", json={"text": "Idli"}, headers=H(cuser)).json()["result"]
    r = client.post(f"/api/tasks/{st['task_id']}/cancel", headers=H(cuser))
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert client.post(f"/api/tasks/{st['task_id']}/resume", json={}, headers=H(cuser)).status_code == 409
    assert rt.runner.work_once(["menu_review"]) is None       # cancelled tasks are never claimed
    ev = parse_sse(client.get(f"/api/tasks/{st['task_id']}/events", headers=H(cuser)).text)
    assert ev[-1]["event"] == "task.failed" and ev[-1]["data"]["data"]["error"]["code"] == "cancelled"
    assert client.get("/api/tasks/00000000-0000-0000-0000-000000000000/events", headers=H(cuser)).status_code == 404
    with rt.factory() as c:                                    # TaskDef.on_failed closes the scan
        assert c.execute("select status, error from public.menu_scans where id = %s",
                         (st["scan_id"],)).fetchone() == {"status": "failed", "error": "cancelled"}


def test_menu_images_must_be_in_users_folder(api, cuser):
    client, *_ = api
    r = client.post("/api/actions/start_menu_review", json={"images": ["someone-else/p1.jpg"]}, headers=H(cuser))
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden_path"
    r = client.post("/api/actions/start_menu_review", json={"images": ["../x.jpg"]}, headers=H(cuser))
    assert r.status_code == 422


def test_dispatch_reminder_push_and_habit_rebuild_via_outbox(api, cuser):
    client, rt, push, rebuilt = api
    with rt.factory() as c:
        c.execute("""insert into public.push_subscriptions (user_id, endpoint, p256dh, auth)
                     values (%s, %s, 'k', 'a')""", (cuser, f"https://push.example/{cuser}"))
        rid = c.execute("""insert into public.reminders (user_id, kind, due_at, expires_at, payload)
                           values (%s, 'meal_followup', now() - interval '1 minute', now() + interval '1 day',
                                   '{"chosen": {"name": "Dal tadka"}}') returning id""", (cuser,)).fetchone()["id"]
    d = client.post("/api/actions/draft_log", json={"text": "idli"}, headers=H(cuser)).json()["result"]["draft_id"]
    client.post("/api/actions/confirm_log", json={"draft_id": d}, headers=H(cuser, "x"))
    with rt.factory() as c:
        c.execute("update public.outbox set available_at = now() where user_id = %s", (cuser,))
    assert client.post("/internal/dispatch").status_code == 403
    st = client.post("/internal/dispatch", headers={"x-cron-secret": "s3cret"}).json()
    assert st["reminders"] >= 1 and st["sent"] >= 2
    assert any("Dal tadka" in p["body"] and p["url"] == f"/today?log={rid}" for _, p in push.sent)
    assert cuser in rebuilt
    with rt.factory() as c:
        assert c.execute("select status, channel from public.reminders where id = %s", (rid,)).fetchone() == \
            {"status": "sent", "channel": "push"}
        assert {r["status"] for r in c.execute("select status from public.outbox where user_id = %s",
                                               (cuser,)).fetchall()} == {"sent"}
    # a second cycle sends nothing new (dedupe + status)
    before = len(push.sent)
    client.post("/internal/dispatch", headers={"x-cron-secret": "s3cret"})
    assert len(push.sent) == before


def test_outbox_retry_then_dead(api, cuser):
    client, rt, *_ = api
    from app.db.repos.outbox import OutboxRepo
    from app.services.outbox.dispatcher import PermanentSendError, run_dispatch_cycle
    calls = []

    def flaky(c, row):
        calls.append(row["id"])
        raise ConnectionError("push service down")

    def gone(c, row):
        raise PermanentSendError("bad payload")
    with rt.factory() as c:
        a = OutboxRepo(c).enqueue("webhook", {"n": 1}, user_id=cuser)
        b = OutboxRepo(c).enqueue("agent_call", {"n": 2}, user_id=cuser)
    for _ in range(5):
        run_dispatch_cycle(rt.factory, {"webhook": flaky, "agent_call": gone})
        with rt.factory() as c:
            c.execute("update public.outbox set available_at = now() where id = %s and status = 'pending'", (a["id"],))
    with rt.factory() as c:
        ra = c.execute("select status, attempts, last_error from public.outbox where id = %s", (a["id"],)).fetchone()
        rb = c.execute("select status, attempts from public.outbox where id = %s", (b["id"],)).fetchone()
    assert ra["status"] == "dead" and ra["attempts"] == 5 and "push service down" in ra["last_error"]
    assert rb == {"status": "dead", "attempts": 1}
