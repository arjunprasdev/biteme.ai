"""Extraction cache by image hash (migration 010). Global: the same menu photo is read once.
Stores normalised items only (no user ids, no paths)."""
from __future__ import annotations

from psycopg.types.json import Jsonb

TTL_DAYS = 30


def get(conn, sha256: str, schema_version: str, mode: str) -> list[dict] | None:
    r = conn.execute("""select items from public.menu_extract_cache
                         where image_sha256 = %s and schema_version = %s and mode = %s and expires_at > now()""",
                     (sha256, schema_version, mode)).fetchone()
    if r is None:
        return None
    conn.execute("""update public.menu_extract_cache set hits = hits + 1 where image_sha256 = %s
                    and schema_version = %s and mode = %s""", (sha256, schema_version, mode))
    return r["items"] if isinstance(r, dict) else r[0]


def put(conn, sha256: str, schema_version: str, mode: str, items: list[dict], job_id: str | None) -> None:
    clean = [{k: v for k, v in i.items() if k not in ("page_no", "menu_item_id")} for i in items]
    conn.execute("""insert into public.menu_extract_cache (image_sha256, schema_version, mode, items, job_id, expires_at)
                    values (%s, %s, %s, %s, %s, now() + make_interval(days => %s))
                    on conflict (image_sha256, schema_version, mode)
                    do update set items = excluded.items, job_id = excluded.job_id, created_at = now(),
                                  expires_at = excluded.expires_at""",
                 (sha256, schema_version, mode, Jsonb(clean), job_id, TTL_DAYS))
