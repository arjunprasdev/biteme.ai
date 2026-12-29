"""ACCEPTANCE: kill the API process (SIGKILL) mid menu review -> restart -> the user resumes at the edit
step with nothing lost, and already-read pages are NOT read again."""
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import psycopg
from psycopg.rows import dict_row

BACKEND = Path(__file__).resolve().parents[1]


def _port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close()
    return p


def _spawn(dsn, port, log, slow_page=None, slow=0.0):
    env = {**os.environ, "DATABASE_URL": dsn, "BITEME_ENV": "test", "BITEME_INPROC_WORKER": "1",
           "BITEME_TASK_LEASE_SECONDS": "3", "BITEME_TASK_HEARTBEAT_SECONDS": "1",
           "BITEME_WORKER_POLL_SECONDS": "0.2", "BITEME_DISPATCH_INTERVAL_SECONDS": "1",
           "B3_READER_LOG": str(log), "B3_SLOW_PAGE": slow_page or "", "B3_SLOW_SECONDS": str(slow),
           "PYTHONPATH": os.pathsep.join([str(BACKEND), os.environ.get("PYTHONPATH", "")])}
    p = subprocess.Popen([sys.executable, "-m", "tests.b3_server", str(port)], cwd=BACKEND, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=0.5).status_code == 200:
                return p
        except httpx.HTTPError:
            time.sleep(0.1)
    p.kill()
    raise RuntimeError(p.stdout.read().decode()[-2000:])


def _wait(pred, timeout=20.0, every=0.1):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = pred()
        if v:
            return v
        time.sleep(every)
    raise AssertionError("timed out")


def _reads(log: Path) -> list[str]:
    return [json.loads(l)["page"] for l in log.read_text().splitlines()] if log.exists() else []


def test_kill_api_mid_menu_review_then_resume(migrated_dsn, cuser, tmp_path):
    log = tmp_path / "reads.jsonl"
    port = _port()
    base = f"http://127.0.0.1:{port}"
    H = {"X-Debug-User-Id": str(cuser)}
    pages = [f"menus/{cuser}/p1.jpg", f"menus/{cuser}/p2.jpg", f"menus/{cuser}/p3.jpg"]

    api = _spawn(migrated_dsn, port, log, slow_page=pages[2], slow=60)        # page 3 hangs
    try:
        st = httpx.post(f"{base}/api/actions/start_menu_review", json={"images": pages, "restaurant_name": "Cafe X"},
                        headers={**H, "Idempotency-Key": "scan-1"}).json()["result"]
        _wait(lambda: pages[2] in _reads(log))                                # worker is inside page 3
    finally:
        api.send_signal(signal.SIGKILL)                                       # crash, no cleanup
        api.wait(5)

    with psycopg.connect(migrated_dsn, row_factory=dict_row) as c:
        t = c.execute("select status, attempts from public.ai_tasks where id = %s", (st["task_id"],)).fetchone()
        steps = c.execute("select name, status from public.ai_task_steps where task_id = %s order by step_no",
                          (st["task_id"],)).fetchall()
    assert t["status"] == "running" and t["attempts"] == 1                    # orphaned with a lease
    assert [(s["name"], s["status"]) for s in steps] == [("read_page_1", "succeeded"), ("read_page_2", "succeeded"),
                                                        ("read_page_3", "running")]
    assert _reads(log) == pages

    api = _spawn(migrated_dsn, port, log)                                     # restart (page 3 fast now)
    try:
        def waiting():
            ts = httpx.get(f"{base}/api/tasks/active", headers=H).json()["tasks"]
            return next((x for x in ts if x["task_id"] == st["task_id"] and x["status"] == "waiting_user"), None)
        w = _wait(waiting)
        # resumed at the edit step; pages 1-2 were NOT read again, only page 3
        assert _reads(log) == pages + [pages[2]]
        items = w["waiting"]["card"]["items"]
        assert len(items) == 6 and {i["page_no"] for i in items} == {1, 2, 3}
        assert all(p["status"] == "done" for p in w["waiting"]["card"]["pages"])

        edited = [i for i in items if i["page_no"] != 2] + [{"page_no": 2, "name": "Filter coffee"}]
        r = httpx.post(f"{base}/api/actions/verify_menu", json={"scan_id": st["scan_id"], "items": edited}, headers=H)
        assert r.status_code == 200, r.text
        # follow the live stream from the last seen event until the task finishes
        with httpx.stream("GET", f"{base}/api/tasks/{st['task_id']}/events",
                          headers={**H, "Last-Event-ID": str(w["last_seq"])}, timeout=30) as s:
            body = "".join(s.iter_text())
        types = [l.split(": ", 1)[1] for l in body.splitlines() if l.startswith("event: ")]
        assert types[-1] == "task.finished" and "waiting_user" not in types
        done = httpx.get(f"{base}/api/tasks/{st['task_id']}", headers=H).json()
        assert done["status"] == "succeeded"
        assert [i["name"] for i in done["result"]["items"]] == [i["name"] for i in edited]
        assert _reads(log) == pages + [pages[2]]                              # no re-reads after resume
    finally:
        api.send_signal(signal.SIGTERM)
        api.wait(10)
