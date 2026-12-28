"""EmbeddingGemma 2: find the endpoint and model id (neither is in the official SDK), then measure the embedding
dimension (needed by B1/B2 for food_embeddings + the HNSW index), the largest accepted batch, latency and whether
`dimensions` (Matryoshka truncation) is honoured.

  cd backend && python -m spikes.embeddings [--model embeddinggemma-2] [--path /v1/embeddings]
"""
from __future__ import annotations

import argparse
import math
from typing import Any

import httpx

from spikes._common import Config, Report, call, cli, fmt_ms, http_client, short, summarize

NAME = "embeddings"
MODEL_GUESSES = ("embeddinggemma-2", "embeddinggemma2", "embedding-gemma-2", "embeddinggemma", "sarvam-embedding")
PATH_GUESSES = ("/v1/embeddings", "/v2/embeddings", "/embeddings")
BATCHES = (1, 8, 32, 64, 128, 256)
WORDS = ("paneer tikka", "dal makhani", "masala dosa", "chicken biryani", "idli sambar", "rajma chawal", "poha",
         "aloo paratha", "greek yogurt bowl", "quinoa salad", "penne arrabbiata", "filter coffee")


def vectors(body: Any) -> list[list[float]]:
    data = body.get("data") if isinstance(body, dict) else None
    if isinstance(data, list):
        return [d.get("embedding") for d in data if isinstance(d, dict) and isinstance(d.get("embedding"), list)]
    if isinstance(body, dict) and isinstance(body.get("embeddings"), list):
        return body["embeddings"]
    return []


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    return dot / ((math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))) or 1.0)


async def discover(client: httpx.AsyncClient, report: Report, args: argparse.Namespace) -> tuple[str, str] | None:
    listed = await call(client, "GET", "/v2/models")
    ids = [m.get("id", "") for m in (listed.body or {}).get("data", [])] if isinstance(listed.body, dict) else []
    from_catalogue = [i for i in ids if "embed" in i.lower()]
    report.fact("Embedding models in catalogue", "GET /v2/models ids containing 'embed'", from_catalogue or "none")
    models = [args.model] if args.model else list(dict.fromkeys([*from_catalogue, *MODEL_GUESSES]))
    paths = [args.path] if args.path else list(PATH_GUESSES)
    attempts = []
    for path in paths:
        for model in models:
            res = await call(client, "POST", path, json={"model": model, "input": ["paneer tikka"]})
            attempts.append({"path": path, "model": model, "status": res.status, "body": short(res.body or res.text, 200)})
            if res.ok and vectors(res.body):
                report.raw["discovery"] = attempts
                return path, model
            if res.status == 404 and "model" not in short(res.body or res.text).lower():
                break  # path does not exist; skip remaining models for it
    report.raw["discovery"] = attempts
    return None


async def run(cfg: Config, report: Report, args: argparse.Namespace) -> None:
    async with http_client(cfg) as client:
        found = None
        with report.step("discover endpoint"):
            found = await discover(client, report, args)
        if not found:
            report.unknown("EmbeddingGemma 2", "endpoint / model id",
                           f"no 2xx from {list(PATH_GUESSES)} × models; see out/embeddings.json raw.discovery — "
                           "ask Sarvam for the endpoint, then rerun with --path/--model")
            report.unknown("EmbeddingGemma 2", "embedding dimension", "blocked on the endpoint")
            return
        path, model = found
        report.fact("EmbeddingGemma 2", "endpoint · model", f"POST {path} · {model}")
        with report.step("dimension"):
            res = await call(client, "POST", path, json={"model": model, "input": ["paneer tikka"]})
            vec = vectors(res.body)[0]
            norm = math.sqrt(sum(x * x for x in vec))
            report.raw["single"] = {"ms": res.ms, "usage": (res.body or {}).get("usage"), "keys": list(res.body)}
            report.fact("EmbeddingGemma 2", "embedding dimension", len(vec),
                        note=f"L2 norm {norm:.3f} ({'normalised' if abs(norm - 1) < 0.01 else 'not normalised'})")
        with report.step("batch sizes"):
            per_batch: dict[int, Any] = {}
            for size in BATCHES:
                inputs = [f"{WORDS[i % len(WORDS)]} {i}" for i in range(size)]
                runs = [await call(client, "POST", path, json={"model": model, "input": inputs}) for _ in range(2)]
                if not all(r.ok for r in runs):
                    bad = next(r for r in runs if not r.ok)
                    per_batch[size] = {"status": bad.status, "error": short(bad.body or bad.text, 200)}
                    break
                stats = summarize([r.ms for r in runs])
                per_batch[size] = {"latency": stats, "per_item_ms": round(stats["p50"] / size, 2),
                                   "returned": len(vectors(runs[0].body))}
            report.raw["batches"] = per_batch
            ok_sizes = [s for s, v in per_batch.items() if "latency" in v]
            report.fact("EmbeddingGemma 2", "max batch accepted (tested up to 256)",
                        max(ok_sizes) if ok_sizes else "none",
                        note=f"first refused: {next((s for s in per_batch if s not in ok_sizes), 'none')}")
            if 1 in per_batch and "latency" in per_batch[1]:
                report.fact("EmbeddingGemma 2", "latency batch=1", fmt_ms(per_batch[1]["latency"]))
            big = max(ok_sizes, default=None)
            if big and big > 1:
                report.fact("EmbeddingGemma 2", f"latency batch={big}",
                            f"{fmt_ms(per_batch[big]['latency'])} · {per_batch[big]['per_item_ms']} ms/item")
        with report.step("dimensions param"):
            res = await call(client, "POST", path, json={"model": model, "input": ["paneer tikka"], "dimensions": 256})
            got = len(vectors(res.body)[0]) if res.ok and vectors(res.body) else None
            report.fact("EmbeddingGemma 2", "dimensions=256 (Matryoshka)",
                        f"returned {got} dims" if got else f"HTTP {res.status} {short(res.body or res.text, 120)}")
        with report.step("multilingual sanity"):
            texts = ["paneer tikka", "पनीर टिक्का", "grilled cottage cheese skewers", "chocolate cake"]
            res = await call(client, "POST", path, json={"model": model, "input": texts})
            v = vectors(res.body)
            sims = {t: round(cosine(v[0], v[i]), 3) for i, t in enumerate(texts) if i}
            report.fact("EmbeddingGemma 2", "cosine('paneer tikka', …)", sims,
                        note="expect Hindi + English paraphrase above the unrelated dessert")


def add_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--model", help="skip discovery and use this model id")
    p.add_argument("--path", help="skip discovery and use this endpoint path, e.g. /v1/embeddings")


if __name__ == "__main__":
    cli(NAME, run, add_args)
