"""Task runner against Postgres with COMMITTED data (several connections, like real workers)."""
import pytest

from app.db.repos.tasks import TaskRepo
from app.providers.resilience import ProviderTimeout
from app.services.outbox.dispatcher import run_dispatch_cycle
from app.tasks import runner as R


@pytest.fixture
def kind(monkeypatch):
    """Register a test TaskDef under an existing kind ('resolve_dish' — CHECK constraint)."""
    calls = []
    behaviour = {}

    def mk(name):
        def fn(ctx):
            calls.append(name)
            b = behaviour.get(name)
            if b == "timeout":
                raise ProviderTimeout("sarvam_chat", "slow")
            if b == "boom":
                raise ValueError("bad data")
            if b == "wait" and "answer" not in ctx.input:
                raise R.WaitForUser("need_answer", card={"card": "followup", "reminder_id": None, "prompt": "?"})
            ctx.emit("text.delta", {"text": name})
            return {"name": name, "answer": ctx.input.get("answer")}
        return fn

    td = R.TaskDef(kind="resolve_dish", max_attempts=3, resume_keys=frozenset({"answer"}),
                   steps=lambda inp: [R.StepDef("a", mk("a"), key=lambda i: i.get("x")),
                                      R.StepDef("b", mk("b"), key=lambda i: i.get("answer")),
                                      R.StepDef("c", mk("c"), key=lambda i: None, optional=True)],
                   finish=lambda inp, out: {"done": sorted(k for k, v in out.items() if v)},
                   on_failed=lambda conn, task, err: behaviour.setdefault("_failed", err["code"]))
    monkeypatch.setitem(R.TASKS, "resolve_dish", td)
    return {"calls": calls, "behaviour": behaviour}


def _start(factory, uid, **inp):
    with factory() as c:
        return R.TaskRunner.start(c, kind="resolve_dish", user_id=uid, input=inp, idempotency_key=inp.get("key"))


def _events(factory, tid):
    with factory() as c:
        return TaskRepo(c).events_since(tid, 0)


def _task(factory, tid):
    with factory() as c:
        return TaskRepo(c).get(tid)


def _due_now(factory, tid):
    with factory() as c:
        c.execute("update public.ai_tasks set available_at = now() where id = %s", (tid,))


def test_happy_path_events_gap_free(factory, cuser, kind):
    t = _start(factory, cuser, x=1)
    run = R.TaskRunner(factory, lease_seconds=10, heartbeat_seconds=2)
    assert run.work_once(["resolve_dish"]) == t["id"]
    row = _task(factory, t["id"])
    assert row["status"] == "succeeded" and row["result"] == {"done": ["a", "b", "c"]} and row["cursor"] == 3
    ev = _events(factory, t["id"])
    assert [e["seq"] for e in ev] == list(range(1, len(ev) + 1))
    assert ev[0]["type"] == "task.started" and ev[-1]["type"] == "task.finished"
    assert [e["type"] for e in ev].count("text.delta") == 3


def test_idempotent_start(factory, cuser, kind):
    a = _start(factory, cuser, x=1, key="k1")
    b = _start(factory, cuser, x=1, key="k1")
    assert a["id"] == b["id"] and a["created"] and not b["created"]
    assert len(_events(factory, a["id"])) == 1


def test_retryable_failure_backs_off_and_skips_succeeded_steps(factory, cuser, kind):
    kind["behaviour"]["b"] = "timeout"
    t = _start(factory, cuser, x=1)
    run = R.TaskRunner(factory, lease_seconds=10, heartbeat_seconds=2)
    run.work_once(["resolve_dish"])
    row = _task(factory, t["id"])
    assert row["status"] == "queued" and row["error"]["retryable"] and row["error"]["code"] == "provider_unavailable"
    assert run.work_once(["resolve_dish"]) is None          # backoff: not due yet
    kind["behaviour"].clear()
    _due_now(factory, t["id"])
    run.work_once(["resolve_dish"])
    assert _task(factory, t["id"])["status"] == "succeeded"
    assert kind["calls"] == ["a", "b", "b", "c"]             # 'a' was not re-run


def test_retries_exhausted_fail(factory, cuser, kind):
    kind["behaviour"]["a"] = "timeout"
    t = _start(factory, cuser, x=1)
    run = R.TaskRunner(factory, lease_seconds=10, heartbeat_seconds=2)
    for _ in range(3):
        _due_now(factory, t["id"])
        run.work_once(["resolve_dish"])
    row = _task(factory, t["id"])
    assert row["status"] == "failed" and row["attempts"] == 3
    assert _events(factory, t["id"])[-1]["type"] == "task.failed"


def test_permanent_failure(factory, cuser, kind):
    kind["behaviour"]["b"] = "boom"
    t = _start(factory, cuser, x=1)
    R.TaskRunner(factory, lease_seconds=10, heartbeat_seconds=2).work_once(["resolve_dish"])
    row = _task(factory, t["id"])
    assert row["status"] == "failed" and row["error"]["code"] == "internal" and not row["error"]["retryable"]
    assert kind["behaviour"]["_failed"] == "internal"                # TaskDef.on_failed ran


def test_optional_step_failure_is_partial(factory, cuser, kind):
    kind["behaviour"]["c"] = "boom"
    t = _start(factory, cuser, x=1)
    R.TaskRunner(factory, lease_seconds=10, heartbeat_seconds=2).work_once(["resolve_dish"])
    row = _task(factory, t["id"])
    assert row["status"] == "partially_succeeded" and row["result"]["failed_steps"] == ["c"]
    with factory() as c:
        assert TaskRepo(c).get_steps(t["id"])[2]["status"] == "skipped"


def test_menu_unreadable_page_is_skipped_once_and_not_reread(factory, cuser, tmp_path):
    """Page 2 fails permanently -> review card shows it failed; resume with edits does NOT re-read it;
    the task ends partially_succeeded."""
    import app.tasks.menu_review  # noqa: F401
    from tests.b3_support import FakeResolver, FileLogReader

    class Reader(FileLogReader):
        def read_page(self, path):
            items = super().read_page(path)
            if path.endswith("p2.jpg"):
                raise R.PermanentStepError("unreadable", "blurry photo")
            return items
    log = tmp_path / "r.jsonl"
    svc = {"menu_reader": Reader(str(log)), "resolver_factory": FakeResolver}
    run = R.TaskRunner(factory, services=svc, lease_seconds=10, heartbeat_seconds=2)
    pages = [f"{cuser}/p1.jpg", f"{cuser}/p2.jpg"]
    with factory() as c:
        scan = c.execute("insert into public.menu_scans (user_id) values (%s) returning id", (cuser,)).fetchone()["id"]
        t = R.TaskRunner.start(c, kind="menu_review", user_id=cuser,
                               input={"scan_id": str(scan), "pages": [{"page_no": i + 1, "path": p}
                                                                      for i, p in enumerate(pages)]})
    run.work_once(["menu_review"])
    ev = _events(factory, t["id"])
    card = ev[-1]["data"]["card"]
    assert ev[-1]["type"] == "waiting_user" and [p["status"] for p in card["pages"]] == ["done", "failed"]
    with factory() as c:
        R.resume_task(c, t["id"], cuser, {"edits": card["items"] + [{"page_no": 2, "name": "Idli"}]})
    run.work_once(["menu_review"])
    row = _task(factory, t["id"])
    assert row["status"] == "partially_succeeded" and row["result"]["failed_steps"] == ["read_page_2"]
    assert len(log.read_text().splitlines()) == 2                     # p1 once, p2 once — no re-reads


def test_waiting_user_resume_filters_keys_and_skips(factory, cuser, kind):
    kind["behaviour"]["b"] = "wait"
    t = _start(factory, cuser, x=1)
    run = R.TaskRunner(factory, lease_seconds=10, heartbeat_seconds=2)
    run.work_once(["resolve_dish"])
    row = _task(factory, t["id"])
    assert row["status"] == "waiting_user" and row["locked_by"] is None and row["cursor"] == 1
    assert _events(factory, t["id"])[-1]["type"] == "waiting_user"
    with factory() as c:
        r = R.resume_task(c, t["id"], cuser, {"answer": "yes", "x": 999})   # 'x' is not a resume key
    assert r["input"]["answer"] == "yes" and r["input"]["x"] == 1
    run.work_once(["resolve_dish"])
    row = _task(factory, t["id"])
    assert row["status"] == "succeeded"
    assert kind["calls"] == ["a", "b", "b", "c"]


def test_lost_lease_never_commits(factory, cuser, kind):
    """Worker A stalls past its lease; worker B reclaims and finishes; A's late checkpoint is rejected."""
    t = _start(factory, cuser, x=1)
    a = R.TaskRunner(factory, worker_id="A", lease_seconds=10, heartbeat_seconds=2)
    b = R.TaskRunner(factory, worker_id="B", lease_seconds=10, heartbeat_seconds=2)
    with factory() as c:
        claimed_a = TaskRepo(c).claim("A", 10, ["resolve_dish"])
        c.execute("update public.ai_tasks set lease_until = now() - interval '1 second' where id = %s", (t["id"],))
    assert b.work_once(["resolve_dish"]) == t["id"]
    assert a.run(claimed_a) == "lost"
    row = _task(factory, t["id"])
    assert row["status"] == "succeeded" and row["locked_by"] is None
    assert [e["type"] for e in _events(factory, t["id"])].count("task.finished") == 1


def test_cancel_while_waiting(factory, cuser, kind):
    kind["behaviour"]["b"] = "wait"
    t = _start(factory, cuser, x=1)
    R.TaskRunner(factory, lease_seconds=10, heartbeat_seconds=2).work_once(["resolve_dish"])
    with factory() as c:
        assert R.cancel_task(c, t["id"], cuser)["status"] == "cancelled"
    with factory() as c:
        assert R.resume_task(c, t["id"], cuser, {"answer": "x"}) is None
        assert R.cancel_task(c, t["id"], cuser) is None
    ev = _events(factory, t["id"])[-1]
    assert ev["type"] == "task.failed" and ev["data"]["error"]["code"] == "cancelled"


def test_dispatch_reaps_crashed_last_attempt(factory, cuser, kind):
    t = _start(factory, cuser, x=1)
    with factory() as c:
        c.execute("""update public.ai_tasks set status = 'running', attempts = max_attempts, locked_by = 'dead',
                            lease_until = now() - interval '1 minute' where id = %s""", (t["id"],))
    stats = run_dispatch_cycle(factory, {})
    assert stats["reaped_tasks"] >= 1
    assert _task(factory, t["id"])["status"] == "failed"
    ev = _events(factory, t["id"])[-1]
    assert ev["type"] == "task.failed" and ev["data"]["error"]["code"] == "lease_expired"
    with factory() as c:                                   # user can resume a failed task
        assert R.resume_task(c, t["id"], cuser)["status"] == "queued"
