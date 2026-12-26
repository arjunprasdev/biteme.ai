"""Quick end-to-end check of the database and every Sarvam API BiteMe.ai uses.

  cd backend && python -m scripts.smoke_test                         # DB, chat, translate, TTS, STT (on the TTS audio)
  python -m scripts.smoke_test --menu menu.jpg --voice voice.wav     # also Document AI and STT on your own files
"""
import argparse
import asyncio
import mimetypes
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.providers.sarvam import SarvamClient  # noqa: E402

results: list[tuple[str, str, int, str]] = []


async def check(name: str, coro) -> object:
    t0 = time.perf_counter()
    try:
        r = await coro
        results.append(("PASS", name, round((time.perf_counter() - t0) * 1000), str(r)[:90]))
        return r
    except Exception as e:  # noqa: BLE001
        results.append(("FAIL", name, round((time.perf_counter() - t0) * 1000), f"{type(e).__name__}: {e}"[:90]))
        return None


async def db_check() -> str:
    from app.db.pool import close_pool, open_pool
    from app.db.repos.foods import FoodsRepo
    pool = await open_pool()
    try:
        foods = FoodsRepo(pool)
        n = await foods.count()
        hits = await foods.search("dal tadka", limit=1)
        return f"{n} foods; 'dal tadka' -> {hits[0]['name'] if hits else 'no match (seed or ingest foods first)'}"
    finally:
        await close_pool()


async def main(menu: str | None, voice: str | None) -> None:
    s = get_settings()
    if s.database_url:
        await check("db: foods + trigram", db_check())
    else:
        results.append(("SKIP", "db", 0, "DATABASE_URL not set"))
    sarvam = SarvamClient()
    try:
        await check("chat: sarvam-105b", sarvam.chat_json('Return JSON {"high_protein": true|false}.',
                                                          "Is dal tadka high in protein?", max_tokens=200))
        await check("translate: en->ta", sarvam.translate("Less oil, please.", source="en-IN", target="ta-IN"))
        audio = await check("tts: hi-IN", sarvam.tts("मुझे पनीर टिक्का चाहिए।", language_code="hi-IN"))
        if voice:
            data, mime = Path(voice).read_bytes(), mimetypes.guess_type(voice)[0] or "audio/wav"
            await check("stt: your file", sarvam.stt(data, filename=Path(voice).name, mime=mime))
        elif isinstance(audio, bytes) and audio:
            await check("stt: tts loop", sarvam.stt(audio, filename="tts.mp3", mime="audio/mpeg"))
        if menu:
            data, mime = Path(menu).read_bytes(), mimetypes.guess_type(menu)[0] or "image/jpeg"
            await check("docai: menu parse", sarvam.doc_parse(data, filename=Path(menu).name, mime=mime))
    finally:
        await sarvam.aclose()
    for status, name, ms, detail in results:
        print(f"{status}  {ms:>6} ms  {name:22} {detail}")
    if any(r[0] == "FAIL" for r in results):
        sys.exit(1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--menu", help="menu photo for Document AI")
    ap.add_argument("--voice", help="short wav/webm clip for STT")
    a = ap.parse_args()
    asyncio.run(main(a.menu, a.voice))
