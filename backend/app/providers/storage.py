"""Supabase Storage download with the service role key (server-side only)."""
import httpx

from app.core.config import get_settings
from app.core.errors import ProviderError


def download(bucket: str, path: str) -> bytes:
    s = get_settings()
    url = f"{s.supabase_url}/storage/v1/object/{bucket}/{path}"
    headers = {"Authorization": f"Bearer {s.supabase_service_role_key}", "apikey": s.supabase_service_role_key}
    try:
        r = httpx.get(url, headers=headers, timeout=30)
        r.raise_for_status()
        return r.content
    except Exception as e:  # noqa: BLE001
        raise ProviderError("storage", str(e)) from e
