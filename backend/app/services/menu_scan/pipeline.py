"""Menu scan job (ARCHITECTURE.md §3): OCR pages in parallel -> structure -> de-dupe -> match -> rank."""
import logging
from concurrent.futures import ThreadPoolExecutor

from app.core.config import get_settings
from app.db.repos import scans, recos, users
from app.providers import docai, storage
from app.providers.languages import docai_language
from app.services.habit import context
from app.services.knowledge.matcher import match_items
from app.services.knowledge.normalize import norm
from app.services.menu_scan.structurer import structure_page
from app.services.recommendation import engine

log = logging.getLogger(__name__)


def _ocr_one(img: dict, lang: str) -> str | None:
    cached = scans.cached_ocr(img["sha256"])
    if cached:
        scans.update_image(str(img["id"]), "cached", text=cached)
        return cached
    scans.update_image(str(img["id"]), "running")
    try:
        data = storage.download(get_settings().menu_bucket, img["storage_path"])
        ctype = "image/png" if img["storage_path"].lower().endswith(".png") else "image/jpeg"
        text, job = docai.parse_image(data, filename=img["storage_path"].rsplit("/", 1)[-1], content_type=ctype,
                                      language=docai_language(img.get("language_hint") or lang))
        scans.update_image(str(img["id"]), "done", text=text, job=job)
        return text
    except Exception as e:  # noqa: BLE001
        log.exception("ocr failed")
        scans.update_image(str(img["id"]), "failed", error=str(e)[:400])
        return None


def _dedupe(items: list[dict]) -> list[dict]:
    seen: dict[str, dict] = {}
    for it in items:
        key = norm(it.get("name_en") or it["name_raw"])
        if not key:
            continue
        prev = seen.get(key)
        richness = sum(bool(it.get(k)) for k in ("description", "price", "declared_kcal", "veg"))
        if not prev or richness > prev["_rich"]:
            seen[key] = {**it, "_rich": richness}
    return [{k: v for k, v in it.items() if k != "_rich"} for it in seen.values()]


def run(scan_id: str, user_id: str) -> None:
    s = get_settings()
    try:
        scan = scans.get_scan(user_id, scan_id)
        imgs = scans.images(scan_id)
        lang = scan.get("language_hint") or "en-IN"
        scans.set_status(scan_id, "ocr_running", 10)
        with ThreadPoolExecutor(max_workers=s.ocr_concurrency) as ex:
            texts = list(ex.map(lambda im: _ocr_one(im, lang), imgs))
        ok_pages = [(i + 1, t) for i, t in enumerate(texts) if t]
        if not ok_pages:
            scans.set_status(scan_id, "failed", 100, "Couldn't read any menu page. Try a clearer, well-lit photo.")
            return

        scans.set_status(scan_id, "structuring", 35)
        items: list[dict] = []
        with ThreadPoolExecutor(max_workers=s.ocr_concurrency) as ex:
            for page_no, page_items in zip([p for p, _ in ok_pages], ex.map(lambda pt: _safe_structure(pt[1]), ok_pages)):
                items += [{**it, "page_no": page_no} for it in page_items]
        items = _dedupe(items)
        if not items:
            scans.set_status(scan_id, "failed", 100, "I read the photo but found no dishes on it.")
            return

        scans.set_status(scan_id, "matching", 55)
        items = match_items(items)
        rows = scans.insert_items(scan_id, items)
        for it, row in zip(items, rows):
            it["menu_item_id"] = str(row["id"])

        scans.set_status(scan_id, "ranking", 80)
        ctx = context.build(user_id)
        cands = [{"id": it["menu_item_id"], "menu_item_id": it["menu_item_id"], "food_id": it.get("matched_food_id"),
                  "name": it.get("name_en") or it["name_raw"], "name_original": it["name_raw"],
                  "description": it.get("description"), "veg": it.get("veg"),
                  "cooking_method": it.get("cooking_method"), "nutrition": it["nutrition"]} for it in items]
        ranked, rel = engine.rank(cands, ctx)
        sid = recos.create_session(user_id, "restaurant", scan["channel"], scan_id, None, ctx.model_dump(),
                                   ctx.meal_slot, rel, ranked)
        users.add_event(user_id, "scan_completed", {"scan_id": scan_id, "items": len(items)})
        users.add_event(user_id, "reco_shown", {"session_id": sid, "kind": "restaurant"})
        partial = len(ok_pages) < len(imgs)
        scans.set_status(scan_id, "partially_completed" if partial else "completed", 100, reco_id=sid)
    except Exception as e:  # noqa: BLE001
        log.exception("scan failed")
        scans.set_status(scan_id, "failed", 100, f"Something went wrong: {str(e)[:200]}")


def _safe_structure(text: str) -> list[dict]:
    try:
        return structure_page(text)
    except Exception:  # noqa: BLE001
        log.exception("structuring failed")
        return []
