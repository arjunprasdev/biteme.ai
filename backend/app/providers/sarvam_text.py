"""Sarvam text APIs used by voice (B7): Transliterate, Translate and Language Identification.

* `POST /translate` {input (≤2000 chars), source_language_code (or "auto"), target_language_code,
  numerals_format?} → {translated_text, source_language_code}
* `POST /text-lid`  {input (≤1000 chars)} → {language_code, script_code}
Shapes from docs.sarvam.ai (api-reference/text/translate-text, api-reference/text/identify-language), read in B7;
not yet called with a key here. `numerals_format="international"` keeps computed numbers as Western digits.
Translations are cached in-process (dish names and template sentences repeat a lot).
"""
from __future__ import annotations

import os
import threading
from collections import OrderedDict

import httpx

from app.providers.resilience import ProviderError, guarded


class SarvamText:
    def __init__(self, api_key: str | None = None, base: str | None = None, timeout: float = 8.0,
                 cache_size: int = 4000):
        self.key = api_key or os.environ["SARVAM_API_KEY"]
        self.base = (base or os.environ.get("SARVAM_API_BASE", "https://api.sarvam.ai")).rstrip("/")
        self.http = httpx.Client(timeout=timeout, headers={"api-subscription-key": self.key})
        self._cache: OrderedDict[tuple, str] = OrderedDict()
        self._lock = threading.Lock()
        self.cache_size = cache_size

    def _post(self, path: str, body: dict) -> dict:
        r = self.http.post(f"{self.base}{path}", json=body)
        if r.status_code == 429 or r.status_code >= 500:
            raise ProviderError("sarvam_translate", f"HTTP {r.status_code}")
        r.raise_for_status()
        return r.json()

    def translate(self, text: str, source: str, target: str) -> str:
        text = (text or "").strip()
        if not text or source == target:
            return text
        k = (text, source, target)
        with self._lock:
            if k in self._cache:
                self._cache.move_to_end(k)
                return self._cache[k]
        body = {"input": text[:2000], "source_language_code": source, "target_language_code": target,
                "numerals_format": "international"}
        out = guarded("sarvam_translate", self._post, "/translate", body).get("translated_text") or text
        with self._lock:
            self._cache[k] = out
            while len(self._cache) > self.cache_size:
                self._cache.popitem(last=False)
        return out

    def transliterate(self, text: str, source: str, target: str = "en-IN") -> str:
        """Convert script while preserving the user's words; never translate their meaning."""
        text = (text or "").strip()
        if not text or source == target:
            return text
        k = ("transliterate", text, source, target)
        with self._lock:
            if k in self._cache:
                self._cache.move_to_end(k)
                return self._cache[k]
        body = {"input": text[:2000], "source_language_code": source,
                "target_language_code": target, "numerals_format": "international"}
        out = guarded("sarvam_transliterate", self._post, "/transliterate", body).get("transliterated_text") or text
        with self._lock:
            self._cache[k] = out
            while len(self._cache) > self.cache_size:
                self._cache.popitem(last=False)
        return out

    def identify(self, text: str) -> tuple[str | None, str | None]:
        j = guarded("sarvam_lid", self._post, "/text-lid", {"input": (text or "")[:1000]})
        return j.get("language_code"), j.get("script_code")


def default_translator() -> SarvamText | None:
    return SarvamText() if os.environ.get("SARVAM_API_KEY") else None
