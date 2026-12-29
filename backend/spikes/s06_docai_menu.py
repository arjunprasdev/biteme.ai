"""B0 · s06 — Document AI Extract (menu schema) + Classify: lifecycle, confidence/source output, latency.

Extract:  POST /doc-ai/v1/job/extract (multipart: file, schema, output_format=json, mode)
Status:   GET  /doc-ai/v1/job/{job_id}/status   → terminal: completed | partially_completed | failed | rejected
Results:  GET  /doc-ai/v1/job/{job_id}/results  → result + annotations (confidence + sources per field)
Docs: https://docs.sarvam.ai/api-reference/doc-ai/job/extract · https://docs.sarvam.ai/doc-ai/getting-started/overview

Note from the docs: several files in ONE job are read together into ONE merged result. The B5 design needs
per-page isolation, so this spike submits one job per page and also measures a 3-page merged job.

Run:  python make_samples.py && python s06_docai_menu.py [--mode basic|advanced] [--images a.jpg b.jpg ...]
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import time
import uuid
from pathlib import Path

import httpx

from _common import API_BASE, SAMPLES, SpikeResult, headers, trim

DOC = "https://docs.sarvam.ai/api-reference/doc-ai/job/extract"
TERMINAL = {"completed", "partially_completed", "failed", "rejected"}

MENU_SCHEMA = {
    "type": "object",
    "properties": {
        "restaurant_name": {"type": "string", "description": "Restaurant or café name printed on the menu"},
        "items": {"type": "array", "description": "Every orderable dish or drink on the page", "items": {
            "type": "object", "properties": {
                "name": {"type": "string", "description": "Dish name exactly as printed (keep original script)"},
                "section": {"type": "string", "description": "Menu section heading the dish is under"},
                "price": {"type": "number", "description": "Price as a number without currency symbol"},
                "currency": {"type": "string", "description": "Currency code, e.g. INR"},
                "declared_kcal": {"type": "number", "description": "Calories printed for the dish, if any"},
                "veg_flag": {"type": "string", "enum": ["veg", "nonveg", "egg", "unknown"],
                             "description": "Veg/non-veg marking if printed"},
                "description": {"type": "string", "description": "Short description or accompaniments printed"}}}}},
}


def submit_extract(c: httpx.Client, paths: list[Path], mode: str) -> dict:
    files = [("file", (p.name, p.read_bytes(), mimetypes.guess_type(p.name)[0] or "image/png")) for p in paths]
    data = {"schema": json.dumps(MENU_SCHEMA), "output_format": "json", "mode": mode}
    r = c.post("/doc-ai/v1/job/extract", files=files, data=data, headers={"Idempotency-Key": str(uuid.uuid4())})
    r.raise_for_status()
    return r.json()


def wait(c: httpx.Client, job_id: str, timeout_s: float = 300) -> tuple[dict, list[tuple[float, str]]]:
    t0, trail, delay = time.perf_counter(), [], 0.5
    while True:
        r = c.get(f"/doc-ai/v1/job/{job_id}/status"); r.raise_for_status()
        st = r.json()
        status = str(st.get("status") or st.get("job_state") or "").lower()
        trail.append((round(time.perf_counter() - t0, 2), status))
        if status in TERMINAL:
            return st, trail
        if time.perf_counter() - t0 > timeout_s:
            raise TimeoutError(f"job {job_id} still {status} after {timeout_s}s")
        time.sleep(delay); delay = min(delay * 1.5, 3.0)


def run_extract(c, res: SpikeResult, paths: list[Path], mode: str, label: str) -> None:
    t0 = time.perf_counter()
    job = submit_extract(c, paths, mode)
    submit_ms = (time.perf_counter() - t0) * 1000
    st, trail = wait(c, job["job_id"])
    total_s = time.perf_counter() - t0
    r = c.get(f"/doc-ai/v1/job/{job['job_id']}/results"); r.raise_for_status()
    out = r.json()
    items = ((out.get("result") or {}).get("items")) or []
    res.raw[label] = {"job": job, "status": st, "trail": trail, "result": trim(out.get("result"), 3000),
                      "annotations_sample": trim(out.get("annotations"), 3000)}
    res.fact("doc-ai extract", f"{label} items", len(items), DOC)
    res.fact("doc-ai extract", f"{label} submit→terminal s", round(total_s, 1), DOC, note=f"submit {submit_ms:.0f} ms; final {trail[-1][1]}")
    with_kcal = sum(1 for i in items if i.get("declared_kcal") not in (None, ""))
    res.fact("doc-ai extract", f"{label} items with declared_kcal", with_kcal, DOC)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="basic", choices=["basic", "advanced"])
    ap.add_argument("--images", nargs="*", type=Path, default=[])
    args = ap.parse_args()
    res = SpikeResult("s06_docai_menu")
    res.fact("doc-ai", "extract endpoint", "POST /doc-ai/v1/job/extract (async job)", DOC, measured=False)
    res.fact("doc-ai", "multi-file job", "merged into ONE result", DOC, measured=False,
             note="→ one job per page for per-page isolation in B5")
    menus = args.images or sorted(SAMPLES.glob("menu_*.png"))
    if not menus:
        res.error("input", "no menus: run make_samples.py or pass --images"); res.save(); return
    h = headers(json_body=False)
    with httpx.Client(base_url=API_BASE, headers=h, timeout=120) as c:
        for p in menus:
            try:
                run_extract(c, res, [p], args.mode, f"{p.stem}[{args.mode}]")
            except Exception as e:
                res.error(f"extract {p.name}", e)
        if len(menus) >= 2:
            try:
                run_extract(c, res, menus[:3], args.mode, f"merged_{len(menus[:3])}_pages[{args.mode}]")
            except Exception as e:
                res.error("extract merged", e)
        # Classify: parameters beyond `file` are not confirmed from the docs yet — record the raw response/error.
        receipt = SAMPLES / "not_menu_receipt.png"
        for p in [menus[0], receipt] if receipt.exists() else [menus[0]]:
            try:
                r = c.post("/doc-ai/v1/job/classify",
                           files=[("file", (p.name, p.read_bytes(), "image/png"))],
                           headers={"Idempotency-Key": str(uuid.uuid4())})
                body = r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text
                res.raw[f"classify_submit_{p.stem}"] = {"status_code": r.status_code, "body": trim(body, 2000)}
                if r.status_code < 300 and isinstance(body, dict) and body.get("job_id"):
                    st, trail = wait(c, body["job_id"])
                    rr = c.get(f"/doc-ai/v1/job/{body['job_id']}/results")
                    res.raw[f"classify_result_{p.stem}"] = trim(rr.json() if rr.status_code < 300 else rr.text, 2000)
                    res.fact("doc-ai classify", f"{p.stem} done in s", trail[-1][0], DOC)
                else:
                    res.fact("doc-ai classify", f"{p.stem} submit", f"HTTP {r.status_code}", DOC,
                             note="see raw: required params (e.g. labels) to confirm")
            except Exception as e:
                res.error(f"classify {p.name}", e)
    res.save()


if __name__ == "__main__":
    main()
