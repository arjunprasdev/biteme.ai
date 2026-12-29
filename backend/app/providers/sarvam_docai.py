"""Sarvam Document AI — Extract job lifecycle (B5). Request shapes from spike s06 / CONTRACTS §3.

    POST /doc-ai/v1/job/extract   multipart: file, schema (JSON string), output_format=json, mode; header Idempotency-Key
    GET  /doc-ai/v1/job/{id}/status   → status ∈ queued/running/… | completed | partially_completed | failed | rejected
    GET  /doc-ai/v1/job/{id}/results  → {result: {...schema...}, annotations: {...confidence + source per field...}}

One job PER PAGE (a multi-file job is merged into one result — B0 finding). Callers pass
Idempotency-Key = "{task_id}:{page_no}" so a re-submitted page re-attaches server-side.
All calls go through `guarded("sarvam_doc_ai")` (timeout + circuit breaker). 4xx → DocAIRejected (permanent).
Polling only: the webhook option is an open decision (ARCHITECTURE §12) and is not used.

UNVERIFIED until spike s06 runs with a key: the exact status field name (`status` vs `job_state`), the
`annotations` shape (normalised defensively in app.services.menu.extract) and Classify parameters (Classify
is therefore a hook — services["menu_classifier"] — not implemented here).
"""
from __future__ import annotations

import json
import mimetypes
import os
import time
from typing import Callable

import httpx

from app.providers.resilience import ProviderError, guarded

SCHEMA_VERSION = "menu_v1"
TERMINAL = frozenset({"completed", "partially_completed", "failed", "rejected"})
OK_STATES = frozenset({"completed", "partially_completed"})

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


class DocAIRejected(Exception):
    """Our request was refused (4xx other than 429): retrying the same request will not help."""

    def __init__(self, status: int, body: str):
        super().__init__(f"doc-ai HTTP {status}: {body[:200]}")
        self.status = status


def _check(r: httpx.Response) -> httpx.Response:
    if r.status_code == 429 or r.status_code >= 500:
        raise ProviderError("sarvam_doc_ai", f"HTTP {r.status_code}")
    if r.status_code >= 400:
        raise DocAIRejected(r.status_code, r.text)
    return r


class SarvamDocAI:
    def __init__(self, api_key: str | None = None, base: str | None = None, mode: str | None = None,
                 timeout: float = 45.0, http: httpx.Client | None = None, sleep: Callable[[float], None] = time.sleep):
        self.key = api_key or os.environ["SARVAM_API_KEY"]
        self.base = (base or os.environ.get("SARVAM_API_BASE", "https://api.sarvam.ai")).rstrip("/")
        self.mode = mode or os.environ.get("BITEME_DOCAI_MODE", "basic")
        self.http = http or httpx.Client(timeout=timeout, headers={"api-subscription-key": self.key})
        self.sleep = sleep

    # ---- raw calls ----
    def _submit(self, data: bytes, filename: str, idem: str) -> str:
        mime = mimetypes.guess_type(filename)[0] or "image/jpeg"
        r = _check(self.http.post(f"{self.base}/doc-ai/v1/job/extract",
                                  files=[("file", (filename, data, mime))],
                                  data={"schema": json.dumps(MENU_SCHEMA), "output_format": "json", "mode": self.mode},
                                  headers={"Idempotency-Key": idem}))
        body = r.json()
        job = body.get("job_id") or body.get("id")
        if not job:
            raise DocAIRejected(r.status_code, f"no job_id in {str(body)[:200]}")
        return str(job)

    def _status(self, job_id: str) -> str:
        st = _check(self.http.get(f"{self.base}/doc-ai/v1/job/{job_id}/status")).json()
        return str(st.get("status") or st.get("job_state") or "").lower()

    def _results(self, job_id: str) -> dict:
        return _check(self.http.get(f"{self.base}/doc-ai/v1/job/{job_id}/results")).json()

    # ---- guarded API ----
    def submit_extract(self, data: bytes, filename: str, idempotency_key: str) -> str:
        return guarded("sarvam_doc_ai", self._submit, data, filename, idempotency_key)

    def status(self, job_id: str) -> str:
        return guarded("sarvam_doc_ai", self._status, job_id, timeout=15)

    def results(self, job_id: str) -> dict:
        return guarded("sarvam_doc_ai", self._results, job_id)

    def wait(self, job_id: str, max_seconds: float) -> str:
        """Poll with backoff (0.5 s → 3 s) until terminal or `max_seconds`; returns the last status."""
        t0, delay, st = time.monotonic(), 0.5, ""
        while True:
            st = self.status(job_id)
            if st in TERMINAL or time.monotonic() - t0 >= max_seconds:
                return st
            self.sleep(delay)
            delay = min(delay * 1.5, 3.0)


def default_docai() -> SarvamDocAI | None:
    """Extract is used when a key exists and BITEME_MENU_READER != 'ocr' (then pages go to the v1 OCR hook)."""
    if os.environ.get("SARVAM_API_KEY") and os.environ.get("BITEME_MENU_READER", "extract") == "extract":
        return SarvamDocAI()
    return None
