"""EmbeddingGemma 2 via Sarvam (contract: docs/CONTRACTS.md §3). Batch + query embedding with the
required prefixes. Fails loudly if the returned dimension differs from EXPECTED_DIMS — the 009 index is
768-d and must not silently receive other vectors."""
from __future__ import annotations

import os
import time

import httpx

from app.core import usage
from app.providers.resilience import guarded

MODEL = "embeddinggemma-2"
EXPECTED_DIMS = int(os.environ.get("BITEME_EMBED_DIMS", "768"))
DOC_PREFIX = "title: none | text: "
QUERY_PREFIX = "task: search result | query: "


class DimensionMismatch(RuntimeError):
    pass


class SarvamEmbeddings:
    def __init__(self, api_key: str | None = None, base: str | None = None, timeout: float = 30.0):
        self.key = api_key or os.environ["SARVAM_API_KEY"]
        self.base = (base or os.environ.get("SARVAM_API_BASE", "https://api.sarvam.ai")).rstrip("/")
        self.http = httpx.Client(timeout=timeout)

    def _embed(self, texts: list[str]) -> list[list[float]]:
        """B9: through the `sarvam_embeddings` breaker (was unguarded in B2) and metered (units = texts)."""
        t0, ok = time.perf_counter(), False
        try:
            out = guarded("sarvam_embeddings", self._post, texts, timeout=self.http.timeout.read or 30.0)
            ok = True
            return out
        finally:
            usage.record("sarvam_embeddings", "embed", model=MODEL, units=len(texts), unit="texts",
                         latency_ms=round((time.perf_counter() - t0) * 1000, 1), ok=ok)

    def _post(self, texts: list[str]) -> list[list[float]]:
        r = self.http.post(f"{self.base}/v2/embeddings", headers={"api-subscription-key": self.key},
                           json={"model": MODEL, "input": texts})
        r.raise_for_status()
        data = sorted(r.json()["data"], key=lambda d: d["index"])
        vecs = [d["embedding"] for d in data]
        bad = {len(v) for v in vecs} - {EXPECTED_DIMS}
        if bad:
            raise DimensionMismatch(f"embeddinggemma-2 returned dims {bad}, expected {EXPECTED_DIMS}. "
                                    "Do not backfill: add a new partial index migration for the measured size.")
        return vecs

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed([DOC_PREFIX + t for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._embed([QUERY_PREFIX + text])[0]
