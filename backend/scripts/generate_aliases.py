"""Add alternate dish names to `foods.aliases` so menus and spoken requests match the reference data.

Menus and people use regional names in Latin script ("thayir sadam", "dahi chawal" for Curd Rice). The matcher
normalises names to Latin script (the menu structurer and voice flow translate to English first), so we ask
Sarvam-105B for romanised alternate names. Batches ~25 dishes per call; resumable (only foods that have fewer
than --min-aliases aliases are processed).

  cd backend && python -m scripts.generate_aliases --limit 300
"""
import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.providers.sarvam import SarvamClient  # noqa: E402
from app.services.nutrition.text import normalise  # noqa: E402

BATCH = 25
SYSTEM = (
    "For each numbered Indian dish, list up to 6 other names people write on restaurant menus or say aloud: common "
    "English spellings and regional names written in Latin script (e.g. 'Curd Rice' -> ['dahi chawal', "
    "'thayir sadam', 'mosaru anna']). Never list a different dish. Return JSON "
    "{\"items\": [{\"n\": number, \"aliases\": [string]}]}.")


async def run(limit: int | None, min_aliases: int) -> None:
    s = get_settings()
    if not s.database_url or not s.sarvam_api_key:
        sys.exit("DATABASE_URL and SARVAM_API_KEY must be set in backend/.env")
    sarvam = SarvamClient()
    try:
        async with await psycopg.AsyncConnection.connect(s.database_url) as conn:
            cur = await conn.execute(
                "select id, name, name_norm, aliases from foods where cardinality(aliases) < %s order by name"
                + (" limit %s" if limit else ""), (min_aliases, limit) if limit else (min_aliases,))
            foods = await cur.fetchall()
            print(f"{len(foods)} foods need aliases")
            for i in range(0, len(foods), BATCH):
                chunk = foods[i:i + BATCH]
                prompt = "\n".join(f"{j + 1}. {name}" for j, (_, name, _, _) in enumerate(chunk))
                try:
                    data = await sarvam.chat_json(SYSTEM, prompt, max_tokens=2500)
                except Exception as e:  # noqa: BLE001
                    print("  batch failed:", e)
                    continue
                found = {int(it["n"]) - 1: it.get("aliases") or [] for it in (data.get("items") or [])
                         if isinstance(it, dict) and str(it.get("n", "")).isdigit()}
                for j, (fid, _, name_norm, aliases) in enumerate(chunk):
                    new = {normalise(str(a)) for a in found.get(j, [])} - {"", name_norm, *aliases}
                    if new:
                        await conn.execute("update foods set aliases = %s where id = %s",
                                           (sorted({*aliases, *new}), fid))
                await conn.commit()
                print(f"  {min(i + BATCH, len(foods))}/{len(foods)}")
    finally:
        await sarvam.aclose()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--min-aliases", type=int, default=2)
    a = ap.parse_args()
    asyncio.run(run(a.limit, a.min_aliases))
