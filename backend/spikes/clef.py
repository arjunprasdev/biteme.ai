"""Clef (and Sarvam Prism) as the intent router: POST /v2/systemone with one `choice` question over the 25
BiteMe intents. Measures top-1 accuracy on spikes/data/router_eval.jsonl, confidence calibration and latency, then
records the router go/no-go. Optionally checks Clef's image input on a menu photo.

  cd backend && python -m spikes.clef [--models clef,sarvam-prism] [--limit 0] [--image path/to/menu.jpg]
"""
from __future__ import annotations

import argparse
import base64
import mimetypes
from collections import Counter
from pathlib import Path
from typing import Any

import httpx

from spikes._common import (
    Config,
    Report,
    SpikeError,
    call,
    cli,
    fmt_ms,
    http_client,
    load_json,
    load_jsonl,
    sdk_src,
    short,
    summarize,
)

NAME = "clef"
PATH = "/v2/systemone"
SRC = sdk_src("decisions/client.py (create)")
INSTRUCTIONS = ("The state is one message a user said or typed to BiteMe.ai, a food companion app. "
                "Which app intent does it express?")
# Router budget from ARCHITECTURE-v3.1 §2.2 (< 150 ms) and the accuracy bar for replacing heuristics + 105B fallback.
GO_ACCURACY = 0.90
GO_P50_MS = 150
GO_P95_MS = 300


def intent_question(intents: dict[str, str]) -> dict[str, Any]:
    return {"type": "choice", "instructions": INSTRUCTIONS, "criteria": intents}


async def classify(client: httpx.AsyncClient, model: str, text: str, questions: dict[str, Any]) -> tuple[float, dict]:
    res = await call(client, "POST", PATH, json={"model": model, "state": text, "questions": questions})
    if not res.ok:
        raise SpikeError(f"{model}: HTTP {res.status} {short(res.body or res.text)}")
    return res.ms, res.body


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    correct = [r for r in rows if r["predicted"] == r["intent"]]
    by_lang: dict[str, list[bool]] = {}
    for r in rows:
        by_lang.setdefault(r["lang"], []).append(r["predicted"] == r["intent"])
    confusions = Counter(f"{r['intent']} → {r['predicted']}" for r in rows if r["predicted"] != r["intent"])
    gated = {}
    for threshold in (0.3, 0.5, 0.7):
        kept = [r for r in rows if r["confidence"] >= threshold]
        gated[str(threshold)] = {"coverage": round(len(kept) / n, 3) if n else 0,
                                 "accuracy": round(sum(r["predicted"] == r["intent"] for r in kept) / len(kept), 3)
                                 if kept else None}
    mean = lambda xs: round(sum(xs) / len(xs), 3) if xs else None  # noqa: E731
    return {"n": n, "accuracy": round(len(correct) / n, 3) if n else 0,
            "accuracy_by_lang": {k: round(sum(v) / len(v), 3) for k, v in by_lang.items()},
            "latency": summarize([r["ms"] for r in rows]),
            "confidence_correct": mean([r["confidence"] for r in correct]),
            "confidence_wrong": mean([r["confidence"] for r in rows if r not in correct]),
            "confidence_gates": gated, "top_confusions": confusions.most_common(8)}


def verdict(s: dict[str, Any]) -> str:
    lat = s["latency"]
    passed = s["accuracy"] >= GO_ACCURACY and lat.get("p50", 1e9) <= GO_P50_MS and lat.get("p95", 1e9) <= GO_P95_MS
    return "go" if passed else "no-go"


async def run(cfg: Config, report: Report, args: argparse.Namespace) -> None:
    intents: dict[str, str] = load_json("intents.json")["intents"]
    rows = load_jsonl("router_eval.jsonl")
    if args.limit:
        rows = rows[: args.limit]
    unknown = sorted({r["intent"] for r in rows} - set(intents))
    if unknown:
        raise SpikeError(f"router_eval.jsonl uses intents missing from intents.json: {unknown}")
    report.documented("Decision API", f"POST {PATH}", "models: clef, sarvam-prism; question types noul|choice|score; "
                      "no streaming; 60 s timeout", SRC)
    report.documented("Clef limits", "choice criteria", "1–255 options; 65,536 tokens per request; base64 `images`; "
                      "deterministic probabilities", SRC)
    report.documented("Prism limits", "choice criteria", "2–255 options; 32,768 tokens per question; no images", SRC)
    report.raw["eval_size"] = len(rows)
    summaries: dict[str, dict[str, Any]] = {}
    async with http_client(cfg, timeout=65) as client:
        for model in [m.strip() for m in args.models.split(",") if m.strip()]:
            with report.step(f"{model}: intent eval"):
                results = []
                for row in rows:
                    ms, body = await classify(client, model, row["text"], {"intent": intent_question(intents)})
                    ans = body["answers"]["intent"]
                    results.append({**row, "predicted": ans.get("choice"), "confidence": ans.get("confidence", 0.0),
                                    "p_top": (ans.get("probabilities") or {}).get(ans.get("choice")), "ms": ms})
                s = score(results)
                summaries[model] = s
                report.raw[model] = {"summary": s, "results": results, "usage_sample": body.get("usage")}
                report.fact(f"Router eval: {model}", f"{len(intents)} intents, {s['n']} utterances",
                            f"top-1 {s['accuracy']:.0%} {s['accuracy_by_lang']}; {fmt_ms(s['latency'])}")
                report.fact(f"Router eval: {model}", "confidence correct / wrong",
                            f"{s['confidence_correct']} / {s['confidence_wrong']}; gates {s['confidence_gates']}")
            with report.step(f"{model}: multi-question"):
                questions = {
                    "intent": intent_question(intents),
                    "already_ate": {"type": "noul", "instructions": "Does the user say they already ate or drank something?"},
                    "needs_planning": {"type": "noul", "instructions": "Does answering need several steps or tools?"},
                }
                samples = [await classify(client, model, r["text"], questions) for r in rows[:5]]
                report.raw[model]["multi_question"] = [b for _, b in samples]
                report.fact(f"Router eval: {model}", "3 questions in one call (intent + 2 noul)",
                            fmt_ms(summarize([ms for ms, _ in samples])))
        if args.image:
            with report.step("clef: image input"):
                await image_check(client, report, Path(args.image))

    clef = summaries.get("clef")
    rule = f"top-1 ≥ {GO_ACCURACY:.0%} and p50 ≤ {GO_P50_MS} ms and p95 ≤ {GO_P95_MS} ms on router_eval.jsonl"
    if clef:
        report.decide("clef_router", verdict(clef), rule, {"accuracy": clef["accuracy"], "latency": clef["latency"]})
    else:
        report.decide("clef_router", "undecided", rule, "clef eval did not complete")
    if "sarvam-prism" in summaries:
        prism = summaries["sarvam-prism"]
        report.decide("prism_router", verdict(prism), rule, {"accuracy": prism["accuracy"], "latency": prism["latency"]})


async def image_check(client: httpx.AsyncClient, report: Report, image: Path) -> None:
    """Clef reads base64 `images` (URLs are refused). The exact item shape is not in the SDK, so try both."""
    b64 = base64.b64encode(image.read_bytes()).decode()
    mime = mimetypes.guess_type(image.name)[0] or "image/jpeg"
    question = {"is_menu": {"type": "noul", "instructions": "Is this image a restaurant, cafe or food-delivery menu?"}}
    attempts = []
    for label, images in (("[base64]", [b64]), ("[data URL]", [f"data:{mime};base64,{b64}"])):
        res = await call(client, "POST", PATH, json={"model": "clef", "state": "", "questions": question,
                                                      "images": images})
        attempts.append({"shape": label, "status": res.status, "ms": res.ms, "body": res.body or res.text[:300]})
        if res.ok:
            report.fact("Clef image input", f"images={label}",
                        f"is_menu p={res.body['answers']['is_menu'].get('noul')}; {res.ms} ms")
            break
    else:
        report.fact("Clef image input", "images", f"rejected: {[(a['shape'], a['status']) for a in attempts]}",
                    status="failed")
    report.raw["image_check"] = attempts


def add_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--models", default="clef,sarvam-prism")
    p.add_argument("--limit", type=int, default=0, help="only the first N eval utterances (0 = all)")
    p.add_argument("--image", help="menu photo for the optional Clef image check")


if __name__ == "__main__":
    cli(NAME, run, add_args)
