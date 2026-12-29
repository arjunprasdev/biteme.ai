"""Sarvam Decisions API (`POST /v2/systemone`, models `clef` / `sarvam-prism`) — typed choice with a
probability. Request shape from `backend/spikes/s02_router_decisions.py`. Used by the router ONLY when
`BITEME_ROUTER_MODE=decisions` (adopt after the s02 router eval passes: top-1 ≥ 0.90 and p95 ≤ 250 ms)."""
from __future__ import annotations

import os

import httpx

from app.providers.resilience import guarded


class DecisionsClient:
    def __init__(self, model: str | None = None, api_key: str | None = None, base: str | None = None,
                 timeout: float = 2.0):
        self.model = model or os.environ.get("BITEME_ROUTER_MODEL", "clef")
        self.key = api_key or os.environ["SARVAM_API_KEY"]
        self.base = (base or os.environ.get("SARVAM_API_BASE", "https://api.sarvam.ai")).rstrip("/")
        self.http = httpx.Client(timeout=timeout, headers={"api-subscription-key": self.key})

    def _post(self, body: dict) -> dict:
        r = self.http.post(f"{self.base}/v2/systemone", json=body)
        r.raise_for_status()
        return r.json()

    def choose(self, state: str, criteria: dict[str, str], instructions: str) -> tuple[str | None, float | None]:
        body = {"model": self.model, "state": state,
                "questions": {"intent": {"type": "choice", "instructions": instructions, "criteria": criteria}}}
        ans = guarded("sarvam_router", self._post, body, timeout=1.0)["answers"]["intent"]
        return ans.get("choice"), ans.get("confidence")
