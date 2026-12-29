"""Menu photo(s) -> Document AI text -> structured items -> nutrition match -> ranked envelope."""
from __future__ import annotations

import asyncio
import logging
import re

from app.db.repos import Repos
from app.domain.models import Candidate
from app.providers.sarvam import SarvamClient
from app.services.habit.context import build_context
from app.services.nutrition.matcher import best_match, estimate, food_to_candidate
from app.services.recommendation.service import recommend_and_persist

log = logging.getLogger("menu")

STRUCTURE_SYSTEM = (
    "You read OCR text of a restaurant menu (may contain Indian-language text, prices, sections). Return JSON "
    "{\"restaurant_name\": str|null, \"items\": [{\"name\": str (preserve the dish name; transliterate its "
    "script to Latin if needed, but never translate it into another food name), "
    "\"section\": str|null, \"price\": number|null, \"description\": str|null, \"declared_kcal\": number|null}]}. "
    "Only real dishes/drinks; skip headings, taxes, addresses, phone numbers. Max 80 items.")

PRICE_LINE = re.compile(r"^(?P<name>[A-Za-z][A-Za-z ()&'\-/]{2,60}?)[\s.\-–:]*(?:rs\.?|₹|inr)?\s*(?P<price>\d{2,4})(?:/-)?\s*$", re.I)


def _num(v) -> float | None:
    """LLM output may give "₹250", "250/-" or "1,200" where a number is expected."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"\d+(?:\.\d+)?", str(v).replace(",", ""))
    return float(m.group()) if m else None


def clean_item(it: dict) -> dict:
    """Coerce structured fields to the column types and drop implausible declared kcal (ARCHITECTURE §3.3)."""
    price = _num(it.get("price"))
    kcal = _num(it.get("declared_kcal"))
    return {**it, "name": str(it["name"]).strip()[:120],
            "price": price if price is not None and 0 < price < 10_000_000 else None,
            "declared_kcal": kcal if kcal is not None and 20 <= kcal <= 3000 else None}


def heuristic_items(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        line = re.sub(r"[|*#]", " ", line).strip()
        m = PRICE_LINE.match(line)
        if m:
            out.append({"name": m.group("name").strip(), "price": float(m.group("price"))})
    return out


async def structure_menu(sarvam: SarvamClient, text: str) -> tuple[str | None, list[dict]]:
    chunks = [text[i:i + 6000] for i in range(0, min(len(text), 18000), 6000)] or [""]
    name = None
    items: list[dict] = []
    for ch in chunks:
        try:
            data = await sarvam.chat_json(STRUCTURE_SYSTEM, ch, max_tokens=3000)
            name = name or data.get("restaurant_name")
            items.extend(i for i in data.get("items", []) if isinstance(i, dict) and i.get("name"))
        except Exception as e:  # noqa: BLE001
            log.warning("structure failed; heuristic fallback", extra={"data": {"err": str(e)}})
            items.extend(heuristic_items(ch))
    return name, [clean_item(i) for i in items[:80]]


async def items_to_candidates(repos: Repos, sarvam: SarvamClient, items: list[dict]) -> list[tuple[dict, Candidate | None]]:
    sem = asyncio.Semaphore(8)

    async def one(it: dict):
        async with sem:
            return it, await best_match(repos, it["name"])

    matched = await asyncio.gather(*(one(it) for it in items))
    out: list[tuple[dict, Candidate | None]] = []
    to_estimate: list[int] = []
    for it, m in matched:
        declared = it.get("declared_kcal")
        if m:
            c = food_to_candidate(m.food, ref=it["name"], name=it["name"], score=m.score)
            if declared and float(declared) > 0 and c.nutrition.kcal > 0:
                c.nutrition = c.nutrition.scaled(float(declared) / c.nutrition.kcal)
                c.provenance, c.confidence = "declared", 0.85
            it["food_id"], it["match_score"] = m.food["id"], m.score
        else:
            c = None
            to_estimate.append(len(out))
        if c:
            c.price, c.section = it.get("price"), it.get("section")
        out.append((it, c))
    if to_estimate:
        est = await estimate(sarvam, [out[i][0]["name"] for i in to_estimate])
        by_name = {e.name: e for e in est}
        for i in to_estimate:
            it = out[i][0]
            e = by_name.get(it["name"])
            if e:
                if it.get("declared_kcal") and e.nutrition.kcal:
                    e.nutrition = e.nutrition.scaled(float(it["declared_kcal"]) / e.nutrition.kcal)
                    e.provenance = "declared"
                e.price, e.section, e.ref = it.get("price"), it.get("section"), it["name"]
                out[i] = (it, e)
    return out


async def process_scan(repos: Repos, sarvam: SarvamClient, *, user_id: str, scan_id: str,
                       images: list[tuple[bytes, str, str]], menu_text: str | None, restaurant_name: str | None,
                       slot: str | None) -> None:
    try:
        await repos.menus.update_scan(scan_id, status="reading")
        texts = []
        if images:
            texts = await asyncio.gather(*(sarvam.doc_parse(b, filename=n, mime=m) for b, m, n in images))
        raw = "\n\n".join([t for t in texts if t] + ([menu_text] if menu_text else []))
        if not raw.strip():
            raise ValueError("Couldn't read any text from the menu. Try a sharper, well-lit photo.")
        await repos.menus.update_scan(scan_id, status="matching", raw_text=raw[:50000])
        name, items = await structure_menu(sarvam, raw)
        if not items:
            raise ValueError("No dishes found on this menu.")
        pairs = await items_to_candidates(repos, sarvam, items)
        rows = []
        for it, c in pairs:
            rows.append({"name": it["name"], "section": it.get("section"), "price": it.get("price"),
                         "description": it.get("description"),
                         "declared": {"kcal": it["declared_kcal"]} if it.get("declared_kcal") else None,
                         "food_id": it.get("food_id"), "match_score": it.get("match_score"),
                         "nutrition": c.nutrition.model_dump() if c else None,
                         "provenance": c.provenance if c else None})
        ids = await repos.menus.add_items(user_id, scan_id, rows)
        cands = []
        for (it, c), mid in zip(pairs, ids):
            if c:
                c.menu_item_id = mid
                cands.append(c)
        await repos.menus.update_scan(scan_id, status="ranking")
        ctx = await build_context(repos, user_id, slot=slot)
        rname = restaurant_name or name
        env = await recommend_and_persist(
            repos, ctx, kind="restaurant", candidates=cands, scan_id=scan_id,
            input_={"restaurant_name": rname, "n_items": len(items), "n_images": len(images)},
            headline=f"Your best bets at {rname}" if rname else "Your best bets on this menu")
        await repos.menus.update_scan(scan_id, status="done", session_id=env.session_id, restaurant_name=rname)
    except Exception as e:  # noqa: BLE001
        log.exception("scan failed")
        await repos.menus.update_scan(scan_id, status="failed", error=str(e)[:300])
