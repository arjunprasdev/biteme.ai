"""Where menu photos are read from (the client uploads to the private `menu-images` bucket first).

`ImageStore.read(path) -> bytes`. Defaults (first match): BITEME_UPLOAD_DIR → LocalImageStore (dev/tests);
SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY → SupabaseImageStore. MERGE: if v1 already has a storage client,
pass it as services["image_store"] instead.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol

import httpx

from app.providers.resilience import ProviderError, guarded

BUCKET = "menu-images"
MAX_BYTES = 8 * 1024 * 1024            # same limit as the bucket (001/003)


class ImageUnavailable(Exception):
    pass


class ImageStore(Protocol):
    def read(self, path: str) -> bytes: ...


class LocalImageStore:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    def read(self, path: str) -> bytes:
        p = (self.root / path).resolve()
        if self.root not in p.parents:
            raise ImageUnavailable("path escapes the upload dir")
        if not p.is_file():
            raise ImageUnavailable(f"not found: {path}")
        data = p.read_bytes()
        if len(data) > MAX_BYTES:
            raise ImageUnavailable("image larger than 8 MB")
        return data


class SupabaseImageStore:
    def __init__(self, url: str, service_key: str, bucket: str = BUCKET, timeout: float = 20.0):
        self.base = url.rstrip("/")
        self.bucket = bucket
        self.http = httpx.Client(timeout=timeout, headers={"Authorization": f"Bearer {service_key}",
                                                           "apikey": service_key})

    def _get(self, path: str) -> bytes:
        r = self.http.get(f"{self.base}/storage/v1/object/{self.bucket}/{path}")
        if r.status_code == 429 or r.status_code >= 500:
            raise ProviderError("supabase_storage", f"HTTP {r.status_code}")
        if r.status_code >= 400:
            raise ImageUnavailable(f"storage HTTP {r.status_code}")
        if len(r.content) > MAX_BYTES:
            raise ImageUnavailable("image larger than 8 MB")
        return r.content

    def read(self, path: str) -> bytes:
        return guarded("supabase_storage", self._get, path)


def default_image_store() -> ImageStore | None:
    if os.environ.get("BITEME_UPLOAD_DIR"):
        return LocalImageStore(os.environ["BITEME_UPLOAD_DIR"])
    if os.environ.get("SUPABASE_URL") and os.environ.get("SUPABASE_SERVICE_ROLE_KEY"):
        return SupabaseImageStore(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"])
    return None
