"""B5 acceptance: multi-photo menu scan on Document AI Extract (fake provider, real DB, TestClient + runner)."""
import json
from dataclasses import replace

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

import app.tasks.menu_review as MR
from app.api.v3.runtime import build_runtime
from app.api.v3.standalone import create_app
from app.core.settings_v3 import get_settings
from app.services.menu.store import LocalImageStore
from tests.b4_support import seed_catalog_committed, set_profile, unseed_catalog
from tests.b5_support import Crash, FakeDocAI, write_pages

P1 = [{"name": "Masala dosa", "section": "Dosas", "price": 120, "declared_kcal": 410, "veg_flag": "veg"},
      {"name": "Filter coffee", "section": "Beverages", "price": 40}]
P2 = [{"name": "Idli", "price": 60, "veg_flag": "veg"}, {"name": "Sambar", "price": 30}]
P4 = [{"name": "Paneer butter masala", "price": "₹ 280", "veg_flag": "veg"},
      {"name": "Chicken 65", "price": 260, "veg_flag": "nonveg"}]
ANN1 = {"items[0].name": {"confidence": 0.98, "sources": [{"page": 1, "bbox": [10, 20, 200, 40]}]},
        "items[0].price": {"confidence": 0.52}, "items[1].name": {"confidence": 0.95}}


def specs():
    return {"p1.jpg": {"items": P1, "annotations": ANN1}, "p2.jpg": {"items": P2},
            "p3.jpg": {"items": [], "final": "failed"}, "p4.jpg": {"items": P4}}


@pytest.fixture(scope="module")
def catalog(migrated_dsn):
    st = seed_catalog_committed(migrated_dsn)
    yield
    unseed_catalog(migrated_dsn, st)


@pytest.fixture
def mk(migrated_dsn, monkeypatch, catalog, tmp_path):
    monkeypatch.setenv("BITEME_ENV", "test")
    get_settings.cache_clear()
    s = replace(get_settings(), inproc_worker=False, sse_poll_seconds=0.02, sse_max_seconds=5)

    def build(docai, **svc):
        rt = build_runtime(s, dsn=migrated_dsn, services={"chat": None, "docai": docai,
                                                          "image_store": LocalImageStore(tmp_path), **svc})
        rt.runner.backoff_base = 0
        return TestClient(create_app(rt)), rt
    yield build, tmp_path
    get_settings.cache_clear()
    with psycopg.connect(migrated_dsn) as c:
        c.execute("delete from public.menu_extract_cache")
        c.commit()


def H(u, key=None):
    return {"X-Debug-User-Id": str(u), **({"Idempotency-Key": key} if key else {})}


def sse(text):
    out = []
    for block in text.split("\n\n"):
        d = dict(l.split(": ", 1) for l in block.splitlines() if l and not l.startswith(":") and ": " in l)
        if "data" in d:
            out.append({"id": int(d["id"]), "event": d["event"], "data": json.loads(d["data"])["data"]})
    return out


def q(dsn, sql, *a):
    with psycopg.connect(dsn, row_factory=dict_row) as c:
        return c.execute(sql, a).fetchall()


def start(client, user, paths, key="scan"):
    r = client.post("/api/actions/start_menu_review", json={"images": paths, "restaurant_name": "Cafe Udupi",
                                                             "slot": "breakfast"}, headers=H(user, key))
    assert r.status_code == 200, r.text
    return r.json()["result"]


def drain(rt, n=6):
    for _ in range(n):
        if rt.runner.work_once(["menu_review"]) is None:
            return


def test_four_photo_scan_streams_pages_isolates_failure_and_uses_declared(mk, cuser, migrated_dsn):
    build, root = mk
    set_profile(migrated_dsn, cuser, diet="veg")
    fake = FakeDocAI(specs())
    client, rt = build(fake)
    paths = write_pages(root, cuser, "s1", {f"p{i}.jpg": f"img{i}".encode() for i in range(1, 5)})
    st = start(client, cuser, paths)
    t = q(migrated_dsn, "select input from public.ai_tasks where id = %s", st["task_id"])[0]
    assert t["input"]["reader"] == "extract"
    rt.runner.work_once(["menu_review"])

    # all four jobs were submitted (one per page, idempotency key task:page) before any page was polled
    assert sorted(k for k, _ in fake.submits) == [f"{st['task_id']}:{i}" for i in range(1, 5)]
    first_wait = next(i for i, (k, _) in enumerate(fake.log) if k == "wait")
    assert all(k == "submit" for k, _ in fake.log[:first_wait]) and first_wait == 4

    evs = sse(client.get(f"/api/tasks/{st['task_id']}/events", headers=H(cuser)).text)
    cards = [e["data"]["card"] for e in evs if e["event"] == "card"]
    assert [[p["status"] for p in c["pages"]] for c in cards] == [
        ["done", "pending", "pending", "pending"], ["done", "done", "pending", "pending"],
        ["done", "done", "failed", "done"]]                     # page 3 failed alone; page 4 still streamed
    assert all(c["provisional"] for c in cards)
    assert evs[-1]["event"] == "waiting_user"
    review = evs[-1]["data"]["card"]
    assert not review["provisional"] and [p["status"] for p in review["pages"]] == ["done", "done", "failed", "done"]
    assert review["pages"][2]["error"] == "extract_failed"
    dosa = next(i for i in review["items"] if i["name"] == "Masala dosa")
    assert dosa["low_confidence_fields"] == ["price"] and dosa["menu_item_id"]
    rows = q(migrated_dsn, "select name, page_no, extract_confidence, source_location, veg_flag, user_edited "
                           "from public.menu_items where scan_id = %s", st["scan_id"])
    assert len(rows) == 6 and {r["page_no"] for r in rows} == {1, 2, 4}
    d = next(r for r in rows if r["name"] == "Masala dosa")
    assert d["extract_confidence"]["name"] == 0.98 and d["source_location"] and d["veg_flag"] == "veg"
    assert q(migrated_dsn, "select status from public.menu_scans where id = %s", st["scan_id"])[0]["status"] == "reviewing"

    # finish: user keeps everything (removes Chicken 65), declared kcal must win in ranking
    edits = [i for i in review["items"] if i["name"] != "Chicken 65"]
    assert client.post("/api/actions/verify_menu", json={"scan_id": st["scan_id"], "items": edits},
                       headers=H(cuser)).status_code == 200
    rt.runner.work_once(["menu_review"])
    task = client.get(f"/api/tasks/{st['task_id']}", headers=H(cuser)).json()
    assert task["status"] == "partially_succeeded" and task["result"]["failed_steps"] == ["extract_page_3"]
    mi = q(migrated_dsn, "select name, provenance, nutrition from public.menu_items where scan_id = %s",
           st["scan_id"])
    assert "Chicken 65" not in {r["name"] for r in mi}
    md = next(r for r in mi if r["name"] == "Masala dosa")
    assert md["provenance"] == "declared" and md["nutrition"]["kcal"] == 410
    src = md["nutrition"]["sources"][0]
    kind = q(migrated_dsn, "select kind, title from public.nutrient_sources where id = %s", src["source_id"])[0]
    assert kind == {"kind": "menu", "title": "Menu: Cafe Udupi"}
    card = task["result"]["card"]
    comps = [c for it in card["items"] for c in it["components"] if c["name"] == "Masala dosa"]
    assert comps and all(c["nutrition"]["provenance"] == "declared" and c["nutrition"]["kcal"] == 410 for c in comps)
    assert q(migrated_dsn, "select status from public.menu_scans where id = %s", st["scan_id"])[0]["status"] == "partially_done"
    linked = q(migrated_dsn, "select count(*) n from public.reco_items where session_id = %s and menu_item_id is not null",
               card["session_id"])[0]["n"]
    assert linked >= 1
    assert sorted(f for k, f in fake.log if k == "submit") == ["p1.jpg", "p2.jpg", "p3.jpg", "p4.jpg"]  # never resubmitted


def test_draft_edits_survive_reload(mk, cuser, migrated_dsn):
    build, root = mk
    client, rt = build(FakeDocAI(specs()))
    st = start(client, cuser, write_pages(root, cuser, "s2", {"p1.jpg": b"a1", "p2.jpg": b"a2"}))
    rt.runner.work_once(["menu_review"])
    w = next(t for t in client.get("/api/tasks/active", headers=H(cuser)).json()["tasks"] if t["task_id"] == st["task_id"])
    items = w["waiting"]["card"]["items"]
    items[0] = {**items[0], "name": "Masala dosa (ghee)", "price": 140}
    items.append({"page_no": 2, "name": "Medu vada", "price": 50})
    r = client.post("/api/actions/verify_menu", json={"scan_id": st["scan_id"], "items": items, "draft": True},
                    headers=H(cuser))
    assert r.status_code == 200 and r.json()["result"]["draft_saved"]
    # "reload": a fresh client asks for active tasks — the edited list comes back, task still waiting
    w2 = next(t for t in client.get("/api/tasks/active", headers=H(cuser)).json()["tasks"] if t["task_id"] == st["task_id"])
    assert w2["status"] == "waiting_user"
    names = [i["name"] for i in w2["waiting"]["card"]["items"]]
    assert names[0] == "Masala dosa (ghee)" and "Medu vada" in names
    assert [p["status"] for p in w2["waiting"]["card"]["pages"]] == ["done", "done"]
    rows = {r["name"]: r for r in q(migrated_dsn, "select name, price, user_edited from public.menu_items "
                                                  "where scan_id = %s", st["scan_id"])}
    assert rows["Masala dosa (ghee)"]["user_edited"] and float(rows["Masala dosa (ghee)"]["price"]) == 140
    assert rows["Medu vada"]["user_edited"] and not rows["Idli"]["user_edited"]
    # finishing with the reloaded list works and keeps the same rows
    assert client.post("/api/actions/verify_menu", json={"scan_id": st["scan_id"], "items": w2["waiting"]["card"]["items"]},
                       headers=H(cuser)).status_code == 200
    rt.runner.work_once(["menu_review"])
    assert client.get(f"/api/tasks/{st['task_id']}", headers=H(cuser)).json()["status"] == "succeeded"
    assert len(q(migrated_dsn, "select id from public.menu_items where scan_id = %s", st["scan_id"])) == 5


def test_crash_mid_submit_reattaches_without_resubmitting(mk, cuser, migrated_dsn, monkeypatch):
    build, root = mk
    sp = specs()
    sp["p3.jpg"] = {"items": P2, "crash_on_submit": True}
    fake = FakeDocAI(sp)
    monkeypatch.setattr(MR, "_pool", __import__("concurrent.futures").futures.ThreadPoolExecutor(max_workers=1))
    client, rt = build(fake)
    st = start(client, cuser, write_pages(root, cuser, "s3", {f"p{i}.jpg": f"c{i}".encode() for i in range(1, 5)}))
    with pytest.raises(Crash):
        rt.runner.work_once(["menu_review"])
    ref = q(migrated_dsn, "select external_ref, status from public.ai_task_steps where task_id = %s and step_no = 1",
            st["task_id"])[0]
    assert set(json.loads(ref["external_ref"])) == {"1", "2"} and ref["status"] == "running"
    with psycopg.connect(migrated_dsn) as c:                    # lease expires (dead worker)
        c.execute("update public.ai_tasks set lease_until = now() - interval '1 second' where id = %s", (st["task_id"],))
        c.commit()
    drain(rt)
    t = client.get(f"/api/tasks/{st['task_id']}", headers=H(cuser)).json()
    assert t["status"] == "waiting_user"
    per_page = {}
    for _, f in fake.submits:
        per_page[f] = per_page.get(f, 0) + 1
    # pages 1-2 were re-attached from external_ref (never sent again); page 4 may have been sent before the
    # crash without being recorded — resending it reuses the same Idempotency-Key, so Document AI has ONE job
    assert per_page["p1.jpg"] == 1 and per_page["p2.jpg"] == 1
    assert len(fake.jobs) == 4 and len(set(fake.jobs.values())) == 4
    assert [p["status"] for p in t["waiting"]["card"]["pages"]] == ["done"] * 4


def test_same_photo_is_served_from_cache(mk, cuser, migrated_dsn):
    build, root = mk
    fake = FakeDocAI(specs())
    client, rt = build(fake)
    st1 = start(client, cuser, write_pages(root, cuser, "s4", {"p1.jpg": b"same-bytes"}), key="a")
    rt.runner.work_once(["menu_review"])
    st2 = start(client, cuser, write_pages(root, cuser, "s5", {"p1.jpg": b"same-bytes"}), key="b")
    rt.runner.work_once(["menu_review"])
    assert len(fake.submits) == 1
    out = q(migrated_dsn, "select output from public.ai_task_steps where task_id = %s and name = 'extract_page_1'",
            st2["task_id"])[0]["output"]
    assert out["via"] == "cache" and [i["name"] for i in out["items"]] == ["Masala dosa", "Filter coffee"]
    assert q(migrated_dsn, "select hits from public.menu_extract_cache")[0]["hits"] == 1
    assert st1["task_id"] != st2["task_id"]


def test_slow_job_retries_and_reattaches(mk, cuser, migrated_dsn, monkeypatch):
    build, root = mk
    sp = {"p1.jpg": {"items": P1, "running_polls": 1}}
    fake = FakeDocAI(sp)
    monkeypatch.setattr(MR, "PAGE_WAIT_S", 0)
    client, rt = build(fake)
    st = start(client, cuser, write_pages(root, cuser, "s6", {"p1.jpg": b"slow"}))
    rt.runner.work_once(["menu_review"])
    t = q(migrated_dsn, "select status, attempts from public.ai_tasks where id = %s", st["task_id"])[0]
    assert t["status"] == "queued" and t["attempts"] == 1
    assert q(migrated_dsn, "select external_ref from public.ai_task_steps where task_id = %s and name = 'extract_page_1'",
             st["task_id"])[0]["external_ref"] == "job-1"
    drain(rt)
    assert client.get(f"/api/tasks/{st['task_id']}", headers=H(cuser)).json()["status"] == "waiting_user"
    assert len(fake.submits) == 1 and fake.polls["job-1"] == 2


def test_rejected_page_falls_back_to_ocr_reader(mk, cuser, migrated_dsn):
    build, root = mk

    class OCR:
        calls = []

        def read_page(self, path):
            OCR.calls.append(path)
            return [{"name": "Upma", "price": 50}]
    sp = {"p1.jpg": {"items": P1}, "p2.jpg": {"items": [], "reject_submit": True}}
    client, rt = build(FakeDocAI(sp), menu_reader=OCR())
    st = start(client, cuser, write_pages(root, cuser, "s7", {"p1.jpg": b"r1", "p2.jpg": b"r2"}))
    rt.runner.work_once(["menu_review"])
    t = client.get(f"/api/tasks/{st['task_id']}", headers=H(cuser)).json()
    assert [p["status"] for p in t["waiting"]["card"]["pages"]] == ["done", "done"]
    assert "Upma" in [i["name"] for i in t["waiting"]["card"]["items"]] and OCR.calls == [f"{cuser}/s7/p2.jpg"]


def test_classifier_and_fast_path_hooks(mk, cuser, migrated_dsn):
    build, root = mk

    class Fast:
        def read_page(self, data):
            return [{"name": "Masala dosa?", "price": None}]
    fake = FakeDocAI(specs())
    client, rt = build(fake, menu_fast_reader=Fast(),
                       menu_classifier=lambda data: {"is_menu": data != b"receipt", "label": "receipt"})
    st = start(client, cuser, write_pages(root, cuser, "s8", {"p1.jpg": b"m1", "p2.jpg": b"receipt"}))
    rt.runner.work_once(["menu_review"])
    evs = sse(client.get(f"/api/tasks/{st['task_id']}/events", headers=H(cuser)).text)
    cards = [e for e in evs if e["event"] == "card"]
    assert cards[0]["data"].get("source") == "fast_path" and cards[0]["data"]["card"]["items"][0]["name"] == "Masala dosa?"
    assert [f for _, f in fake.submits] == ["p1.jpg"]                       # receipt never sent to Extract
    review = evs[-1]["data"]["card"]
    assert [p["status"] for p in review["pages"]] == ["done", "not_menu"]
    assert [i["name"] for i in review["items"]] == ["Masala dosa", "Filter coffee"]   # fast-path items replaced


def test_without_docai_photos_use_ocr_reader_path(mk, cuser, migrated_dsn):
    build, root = mk
    client, rt = build(None)
    st = start(client, cuser, write_pages(root, cuser, "s9", {"p1.jpg": b"o"}))
    t = q(migrated_dsn, "select input from public.ai_tasks where id = %s", st["task_id"])[0]
    assert t["input"]["reader"] == "ocr"
