"""Document AI on menu photos: Extract with the BiteMe menu schema (per-field confidence + source location, job
lifecycle, idempotency, merged multi-image behaviour) and Classify once (menu vs not-menu), plus account limits
from /capabilities. Scores items against ground truth when the synthetic menus are used.

  cd backend && python -m spikes.docai [--images a.jpg b.jpg c.jpg] [--mode basic|advanced]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import uuid
from pathlib import Path
from typing import Any

import httpx

from spikes._common import (
    BACKEND,
    Config,
    Report,
    SpikeError,
    call,
    cli,
    expect_ok,
    fmt_ms,
    http_client,
    now_ms,
    sdk_src,
    short,
    summarize,
    validate_schema,
)
from spikes._menu import MENU_SCHEMA, ground_truth, menu_images, mime, score_items

NAME = "docai"
SRC = sdk_src("doc_ai/client.py (extract, classify, get_status, get_results, get_capabilities)")
TERMINAL = {"completed", "partially_completed", "failed", "rejected"}
NOT_MENU = BACKEND.parent / "docs" / "redesign" / "screenshots" / "home.png"
CATEGORIES = [
    {"type": "menu", "description": "A restaurant, cafe or food-delivery menu listing dishes or drinks with prices."},
    {"type": "not_menu", "description": "Anything that is not a food menu: app screenshots, receipts, food photos."},
]


def text_part(value: str, ctype: str = "text/plain") -> tuple[None, str, str]:
    return (None, value, ctype)


async def poll(client: httpx.AsyncClient, job_id: str, *, interval: float, timeout: float) -> dict[str, Any]:
    t0 = now_ms()
    timeline: list[tuple[float, str]] = []
    polls = 0
    while now_ms() - t0 < timeout * 1000:
        res = await call(client, "GET", f"/doc-ai/v1/job/{job_id}/status")
        polls += 1
        body = expect_ok(res, "status") or {}
        status = str(body.get("status") or body.get("job_state") or "").lower()
        if not timeline or timeline[-1][1] != status:
            timeline.append((round(now_ms() - t0), status))
        if status in TERMINAL:
            return {"timeline": timeline, "status_body": body, "ms": round(now_ms() - t0), "polls": polls}
        await asyncio.sleep(interval)
    raise SpikeError(f"job {job_id} not terminal after {timeout} s: {timeline}")


async def extract(client: httpx.AsyncClient, images: list[Path], args: argparse.Namespace,
                  idempotency_key: str | None = None) -> dict[str, Any]:
    t0 = now_ms()
    files: list[tuple[str, Any]] = [("file", (p.name, p.read_bytes(), mime(p))) for p in images]
    files += [("schema", text_part(json.dumps(MENU_SCHEMA))), ("language", text_part(args.language)),
              ("output_format", text_part("json")), ("mode", text_part(args.mode))]
    key = idempotency_key or uuid.uuid4().hex
    res = await call(client, "POST", "/doc-ai/v1/job/extract", files=files, headers={"Idempotency-Key": key})
    submit = expect_ok(res, "extract submit")
    job = await poll(client, submit["job_id"], interval=args.poll_interval, timeout=args.timeout)
    results = await call(client, "GET", f"/doc-ai/v1/job/{submit['job_id']}/results")
    return {"job_id": submit["job_id"], "idempotency_key": key, "submit_ms": res.ms, "submit": submit, **job,
            "results_ms": results.ms, "results_status": results.status, "results": results.body,
            "ms_total": round(now_ms() - t0)}


def find_items(result: Any) -> list[dict[str, Any]]:
    if isinstance(result, dict):
        if isinstance(result.get("items"), list):
            return [i for i in result["items"] if isinstance(i, dict)]
        for v in result.values():
            found = find_items(v)
            if found:
                return found
    return []


def walk(node: Any, key: str) -> list[Any]:
    if isinstance(node, dict):
        return ([node[key]] if key in node else []) + [x for v in node.values() for x in walk(v, key)]
    if isinstance(node, list):
        return [x for v in node for x in walk(v, key)]
    return []


def analyse(run: dict[str, Any], image: Path | None) -> dict[str, Any]:
    body = run.get("results") or {}
    items = find_items(body.get("result"))
    confidences = [c for c in walk(body.get("annotations"), "confidence") if isinstance(c, (int, float))]
    sources = walk(body.get("annotations"), "sources")
    out = {"status": run["timeline"][-1][1] if run.get("timeline") else None, "items": len(items),
           "schema_errors": validate_schema(body.get("result") or {}, MENU_SCHEMA)[:5],
           "confidence": summarize([c * 100 for c in confidences]) if confidences else None,
           "source_sample": sources[0] if sources else None, "usage": body.get("usage"),
           "top_keys": sorted(body) if isinstance(body, dict) else None}
    truth = ground_truth(image) if image else None
    if truth:
        out["vs_truth"] = score_items(items, truth)
    return out


async def classify(client: httpx.AsyncClient, image: Path, args: argparse.Namespace) -> dict[str, Any]:
    t0 = now_ms()
    request = {"config": {"categories": CATEGORIES}, "output": {"include_evidence": True}}
    files = [("file", (image.name, image.read_bytes(), mime(image))),
             ("request", text_part(json.dumps(request), "application/json"))]
    res = await call(client, "POST", "/doc-ai/v1/job/classify", files=files, data={"language": args.language},
                     headers={"Idempotency-Key": uuid.uuid4().hex})
    submit = expect_ok(res, "classify submit")
    job = await poll(client, submit["job_id"], interval=args.poll_interval, timeout=args.timeout)
    results = await call(client, "GET", f"/doc-ai/v1/job/{submit['job_id']}/results")
    return {"submit": submit, **job, "result": (results.body or {}).get("result"), "results_status": results.status,
            "ms_total": round(now_ms() - t0)}


async def run(cfg: Config, report: Report, args: argparse.Namespace) -> None:
    report.documented("Doc AI Extract", "POST /doc-ai/v1/job/extract (multipart)", "file | upload_ids; schema (JSON "
                      "string, ≤1 MiB, depth ≤12) | config_id; language (default indic); mode basic|advanced; "
                      "model sarvam-vision-v1; Idempotency-Key header", SRC)
    report.documented("Doc AI lifecycle", "GET …/job/{id}/status → …/results", "poll only (no webhook in the API); "
                      "pending → running → completed | partially_completed | failed | rejected; results 409 until "
                      "terminal; extract results = result + annotations (confidence + sources per field) + source_map",
                      SRC)
    report.documented("Doc AI multi-file", "Extract with several files", "read together → ONE merged result "
                      "(B5: one job per photo to keep per-page provenance)", SRC)
    report.documented("Doc AI Classify", "POST /doc-ai/v1/job/classify", "PDF/PNG/JPEG/TIFF, ≤10 docs per request; "
                      "multipart `request` JSON with config.categories; result + review_required; confidence may be "
                      "null", SRC)
    images = menu_images(args.images)
    report.raw["images"] = [str(p) for p in images]
    async with http_client(cfg, timeout=120) as client:
        with report.step("capabilities"):
            res = await call(client, "GET", "/doc-ai/v1/capabilities")
            report.raw["capabilities"] = res.body or res.text
            body = res.body if isinstance(res.body, dict) else {}
            report.fact("Doc AI capabilities", "GET /doc-ai/v1/capabilities",
                        {k: body.get(k) for k in ("limits", "input_formats", "retention_seconds")} if body
                        else f"HTTP {res.status}", status="measured" if body else "failed")
        runs: list[dict[str, Any]] = []
        for image in images:
            with report.step(f"extract {image.name}"):
                r = await extract(client, [image], args)
                a = analyse(r, image)
                runs.append({**r, "image": str(image), "analysis": a})
                report.raw[f"extract_{image.name}"] = r
                report.fact(f"Extract [{image.name}]", f"mode={args.mode} lifecycle",
                            f"{[s for _, s in r['timeline']]}; submit {r['submit_ms']} ms, terminal after "
                            f"{r['ms']} ms ({r['polls']} polls), results {r['results_ms']} ms")
                report.fact(f"Extract [{image.name}]", "items / confidence / source",
                            f"{a['items']} items; confidence×100 {a['confidence']}; source e.g. "
                            f"{short(a['source_sample'], 140)}")
                if a.get("vs_truth"):
                    v = a["vs_truth"]
                    report.fact(f"Extract [{image.name}]", "vs ground truth",
                                f"names {v['name_recall']} recall / {v['name_precision']} precision; price "
                                f"{v['price_accuracy']}; kcal {v['kcal_accuracy']}; veg {v['veg_flag_accuracy']}")
        if runs:
            report.fact("Extract per photo", "submit → results (end to end)", fmt_ms(summarize([r["ms_total"] for r in runs])))
            report.raw["extract_summary"] = {
                Path(r["image"]).name: {"ms_total": r["ms_total"], "analysis": r["analysis"],
                                        "names": [i.get("name") for i in find_items((r["results"] or {}).get("result"))]}
                for r in runs}
            with report.step("idempotency"):
                again = await call(client, "POST", "/doc-ai/v1/job/extract", headers={
                    "Idempotency-Key": runs[0]["idempotency_key"]}, files=[
                    ("file", (images[0].name, images[0].read_bytes(), mime(images[0]))),
                    ("schema", text_part(json.dumps(MENU_SCHEMA))), ("language", text_part(args.language)),
                    ("output_format", text_part("json")), ("mode", text_part(args.mode))])
                same = (again.body or {}).get("job_id") == runs[0]["job_id"]
                report.fact("Extract idempotency", "same Idempotency-Key + same request",
                            f"HTTP {again.status}; same job_id: {same}")
        if len(images) > 1 and not args.skip_merged:
            with report.step("extract merged"):
                r = await extract(client, images, args)
                a = analyse(r, None)
                report.raw["extract_merged"] = {**r, "analysis": a}
                report.fact("Extract merged", f"{len(images)} photos in one job",
                            f"{a['items']} items in one result; {r['ms_total']} ms; source e.g. "
                            f"{short(a['source_sample'], 140)}")
        if not args.skip_classify:
            for image in [images[0], *([NOT_MENU] if NOT_MENU.exists() else [])]:
                with report.step(f"classify {image.name}"):
                    c = await classify(client, image, args)
                    report.raw[f"classify_{image.name}"] = c
                    report.fact(f"Classify [{image.name}]", "categories menu | not_menu",
                                f"{short(c['result'], 200)}; {[s for _, s in c['timeline']]}; {c['ms_total']} ms")


def add_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--images", nargs="+", help="menu photos (default: synthetic menus with ground truth)")
    p.add_argument("--language", default="en-IN")
    p.add_argument("--mode", default="basic", choices=["basic", "advanced"])
    p.add_argument("--poll-interval", type=float, default=1.0)
    p.add_argument("--timeout", type=float, default=240)
    p.add_argument("--skip-merged", action="store_true")
    p.add_argument("--skip-classify", action="store_true")


if __name__ == "__main__":
    cli(NAME, run, add_args)
