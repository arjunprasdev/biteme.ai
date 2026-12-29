"""B0 · s03 — EmbeddingGemma 2: dimension, batch latency, task prefixes, cross-script similarity.

POST /v2/embeddings (OpenAI-compatible), model embeddinggemma-2.
Doc: https://docs.sarvam.ai/api/token-factory/models/embeddinggemma-2

Run:  python s03_embeddings.py
"""
from __future__ import annotations

import math
import time

from _common import SpikeResult, client, pct

DOC = "https://docs.sarvam.ai/api/token-factory/models/embeddinggemma-2"
MODEL = "embeddinggemma-2"
DOC_PREFIX = "title: none | text: "
QUERY_PREFIX = "task: search result | query: "

DISHES = ["Dal tadka", "Paneer butter masala", "Masala dosa", "Chicken biryani", "Rajma chawal", "Poha",
          "Idli sambar", "Chole bhature", "Aloo paratha", "Veg pulao", "Teriyaki noodles", "Caesar salad",
          "Cappuccino", "Upma", "Bisi bele bath", "Pesarattu"]


def embed(c, inputs: list[str]) -> tuple[list[list[float]], float]:
    t0 = time.perf_counter()
    r = c.post("/v2/embeddings", json={"model": MODEL, "input": inputs})
    ms = (time.perf_counter() - t0) * 1000
    r.raise_for_status()
    data = sorted(r.json()["data"], key=lambda d: d["index"])
    return [d["embedding"] for d in data], ms


def cos(a, b):
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def main() -> None:
    res = SpikeResult("s03_embeddings")
    with client() as c:
        try:
            vecs, _ = embed(c, [DOC_PREFIX + "Dal tadka"])
            dims = len(vecs[0])
            norm = math.sqrt(sum(x * x for x in vecs[0]))
            res.fact("embeddings", "dimension", dims, DOC, note="drives 009_embedding_index.sql vector(N)")
            res.fact("embeddings", "unit length", round(norm, 4), DOC)
        except Exception as e:
            res.error("dimension", e)
            res.save()
            return
        for size in (1, 16, 64):
            lat = []
            for _ in range(3):
                try:
                    batch = [DOC_PREFIX + DISHES[i % len(DISHES)] + f" #{i}" for i in range(size)]
                    _, ms = embed(c, batch)
                    lat.append(ms)
                except Exception as e:
                    res.error(f"batch {size}", e)
            res.fact("embeddings", f"batch={size} latency p50 ms", pct(lat, 50), DOC)
        try:
            docs, _ = embed(c, [DOC_PREFIX + d for d in DISHES])
            probes = {"daal tadka": "Dal tadka", "दाल तड़का": "Dal tadka", "தோசை": "Masala dosa",
                      "noodles teriyaki": "Teriyaki noodles", "coffee with milk foam": "Cappuccino"}
            hits, detail = 0, {}
            for q, expected in probes.items():
                qv, _ = embed(c, [QUERY_PREFIX + q])
                scores = sorted(((cos(qv[0], dv), d) for dv, d in zip(docs, DISHES)), reverse=True)
                detail[q] = scores[:3]
                hits += scores[0][1] == expected
            res.raw["probes"] = detail
            res.fact("embeddings", "cross-script top-1 hits", f"{hits}/{len(probes)}", DOC,
                     note="Latin/Devanagari/Tamil probes vs English dish names")
        except Exception as e:
            res.error("probes", e)
    res.save()


if __name__ == "__main__":
    main()
