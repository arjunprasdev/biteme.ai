"""Optional: keep menu photos in the private Supabase Storage bucket `menu-images`."""
from __future__ import annotations

import logging

import httpx

from app.core.config import get_settings

log = logging.getLogger("storage")


async def upload_menu_image(user_id: str, scan_id: str, idx: int, data: bytes, mime: str) -> str | None:
    s = get_settings()
    if not (s.supabase_url and s.supabase_service_role_key):
        return None
    ext = "png" if "png" in mime else "jpg"
    path = f"{user_id}/{scan_id}/{idx}.{ext}"
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(f"{s.supabase_url.rstrip('/')}/storage/v1/object/menu-images/{path}", content=data,
                             headers={"Authorization": f"Bearer {s.supabase_service_role_key}",
                                      "apikey": s.supabase_service_role_key, "Content-Type": mime, "x-upsert": "true"})
            r.raise_for_status()
        return path
    except Exception as e:  # noqa: BLE001
        log.warning("menu image upload failed", extra={"data": {"err": str(e)}})
        return None
