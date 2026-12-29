"""B5 no-DB tests: Extract normalisation (three annotation shapes), Document AI client lifecycle, image store."""
import json

import httpx
import pytest

from app.providers.resilience import ProviderError, reset_breakers
from app.providers.sarvam_docai import MENU_SCHEMA, DocAIRejected, SarvamDocAI
from app.services.menu.extract import normalize_extract
from app.services.menu.store import ImageUnavailable, LocalImageStore

ITEMS = [{"name": "Masala Dosa ", "section": "Dosas", "price": "₹ 120", "declared_kcal": 410, "veg_flag": "Veg"},
         {"name": "Chicken 65", "price": 260, "veg_flag": "non-veg", "declared_kcal": 99999},
         {"name": "x"},                                             # too short → dropped
         {"name": "Filter coffee", "price": "MRP", "currency": "Rs"}]


@pytest.mark.parametrize("ann", [
    {"items[0].name": {"confidence": 0.97, "sources": [{"page": 1, "bbox": [1, 2, 3, 4]}]},
     "items[0].price": {"confidence": 0.41}, "items[1].name": {"confidence": 0.9}},
    {"items": [{"name": {"confidence": 0.97, "source": {"page": 1, "bbox": [1, 2, 3, 4]}}, "price": {"confidence": 0.41}},
               {"name": {"confidence": 0.9}}]},
    [{"path": "items.0.name", "confidence": 0.97, "sources": [{"page": 1, "bbox": [1, 2, 3, 4]}]},
     {"field": "items[0].price", "confidence": 0.41}, {"path": "items.1.name", "confidence": 0.9}],
])
def test_normalize_three_annotation_shapes(ann):
    out = normalize_extract({"result": {"items": ITEMS}, "annotations": ann}, page_no=2)
    assert [i["name"] for i in out] == ["Masala Dosa", "Chicken 65", "Filter coffee"]
    d, c, f = out
    assert d["page_no"] == 2 and d["price"] == 120 and d["currency"] == "INR" and d["declared_kcal"] == 410
    assert d["veg_flag"] == "veg" and d["confidence"]["name"] == 0.97 and d["low_confidence_fields"] == ["price"]
    assert d["source_location"] is not None
    assert c["veg_flag"] == "nonveg" and c["declared_kcal"] is None and "declared_kcal" in c["low_confidence_fields"]
    assert f["price"] is None and "price" in f["low_confidence_fields"] and f["currency"] == "INR"


def test_unknown_annotations_flag_nothing():
    out = normalize_extract({"result": {"items": [{"name": "Idli", "price": 40}]}, "annotations": "??"}, 1)
    assert out[0]["confidence"] == {} and out[0]["low_confidence_fields"] == []


def _client(handler):
    reset_breakers()
    return SarvamDocAI(api_key="k", base="https://api.test",
                       http=httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None)


def test_docai_submit_poll_results():
    seen, polls = {}, {"n": 0}

    def h(req):
        if req.url.path == "/doc-ai/v1/job/extract":
            seen["idem"] = req.headers["Idempotency-Key"]
            seen["body"] = req.content
            return httpx.Response(200, json={"job_id": "j9"})
        if req.url.path.endswith("/status"):
            polls["n"] += 1
            return httpx.Response(200, json={"job_state": "Running" if polls["n"] < 3 else "Completed"})
        return httpx.Response(200, json={"result": {"items": []}, "annotations": {}})
    c = _client(h)
    job = c.submit_extract(b"\xff\xd8img", "p1.jpg", "task-1:1")
    assert job == "j9" and seen["idem"] == "task-1:1"
    assert b'name="schema"' in seen["body"] and json.dumps(MENU_SCHEMA).encode() in seen["body"]
    assert b'name="output_format"' in seen["body"] and b"image/jpeg" in seen["body"]
    assert c.wait("j9", 60) == "completed" and polls["n"] == 3
    assert c.results("j9")["result"] == {"items": []}


def test_docai_errors_are_classified():
    c = _client(lambda req: httpx.Response(503))
    with pytest.raises(ProviderError):
        c.submit_extract(b"x", "p.png", "k")
    c = _client(lambda req: httpx.Response(415, text="unsupported"))
    with pytest.raises(DocAIRejected):
        c.submit_extract(b"x", "p.png", "k")
    reset_breakers()


def test_wait_returns_non_terminal_at_deadline():
    c = _client(lambda req: httpx.Response(200, json={"status": "running"}))
    assert c.wait("j", 0) == "running"


def test_local_store_blocks_escape(tmp_path):
    (tmp_path / "u").mkdir()
    (tmp_path / "u" / "a.jpg").write_bytes(b"1")
    s = LocalImageStore(tmp_path)
    assert s.read("u/a.jpg") == b"1"
    with pytest.raises(ImageUnavailable):
        s.read("../etc/passwd")
    with pytest.raises(ImageUnavailable):
        s.read("u/missing.jpg")
