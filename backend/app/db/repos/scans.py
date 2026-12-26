from psycopg.types.json import Jsonb

from app.db.pool import fetch_all, fetch_one, tx


def create_scan(user_id: str, channel: str, voice_session_id: str | None, restaurant: str | None,
                language_hint: str | None) -> dict:
    with tx() as c:
        return c.execute("insert into menu_scans (user_id, channel, voice_session_id, restaurant_name, "
                         "language_hint, status) values (%(u)s,%(c)s,%(v)s,%(r)s,%(l)s,'uploading') returning *",
                         {"u": user_id, "c": channel, "v": voice_session_id, "r": restaurant,
                          "l": language_hint}).fetchone()


def get_scan(user_id: str, scan_id: str) -> dict | None:
    return fetch_one("select * from menu_scans where id=%(s)s and user_id=%(u)s", {"s": scan_id, "u": user_id})


def set_status(scan_id: str, status: str, progress: int, error: str | None = None,
               reco_id: str | None = None) -> None:
    done = status in ("completed", "partially_completed", "failed", "cancelled")
    with tx() as c:
        c.execute("update menu_scans set status=%(s)s, progress=%(p)s, error=coalesce(%(e)s, error), "
                  "recommendation_session_id=coalesce(%(r)s, recommendation_session_id), updated_at=now(), "
                  "completed_at = case when %(d)s then now() else completed_at end where id=%(id)s",
                  {"s": status, "p": progress, "e": error, "r": reco_id, "d": done, "id": scan_id})


def add_images(scan_id: str, images: list[dict]) -> None:
    with tx() as c:
        c.execute("delete from menu_scan_images where scan_id=%(s)s", {"s": scan_id})
        for i, im in enumerate(images, start=1):
            c.execute("insert into menu_scan_images (scan_id, page_no, storage_path, sha256, language_hint) "
                      "values (%(s)s,%(n)s,%(p)s,%(h)s,%(l)s)",
                      {"s": scan_id, "n": i, "p": im["path"], "h": im["sha256"], "l": im.get("language_hint")})


def images(scan_id: str) -> list[dict]:
    return fetch_all("select * from menu_scan_images where scan_id=%(s)s order by page_no", {"s": scan_id})


def cached_ocr(sha: str) -> str | None:
    r = fetch_one("select ocr_text from menu_scan_images where sha256=%(h)s and ocr_status in ('done','cached') "
                  "and ocr_text is not null limit 1", {"h": sha})
    return r["ocr_text"] if r else None


def update_image(image_id: str, status: str, text: str | None = None, job: str | None = None,
                 error: str | None = None) -> None:
    with tx() as c:
        c.execute("update menu_scan_images set ocr_status=%(s)s, ocr_text=coalesce(%(t)s, ocr_text), "
                  "docai_job_id=coalesce(%(j)s, docai_job_id), error=%(e)s where id=%(id)s",
                  {"s": status, "t": text, "j": job, "e": error, "id": image_id})


def insert_items(scan_id: str, items: list[dict]) -> list[dict]:
    out = []
    with tx() as c:
        for it in items:
            out.append(c.execute(
                "insert into menu_items (scan_id, page_no, section, name_raw, name_en, name_norm, description, "
                "price, declared_kcal, declared_serving, veg, cooking_method, matched_food_id, match_probability, "
                "nutrition) values (%(scan)s,%(page_no)s,%(section)s,%(name_raw)s,%(name_en)s,%(name_norm)s,"
                "%(description)s,%(price)s,%(declared_kcal)s,%(declared_serving)s,%(veg)s,%(cooking_method)s,"
                "%(matched_food_id)s,%(match_probability)s,%(nutrition)s) returning id",
                {**{k: it.get(k) for k in ("page_no", "section", "name_raw", "name_en", "name_norm", "description",
                                          "price", "declared_kcal", "declared_serving", "veg", "cooking_method",
                                          "matched_food_id", "match_probability")},
                 "scan": scan_id, "nutrition": Jsonb(it["nutrition"])}).fetchone())
    return out


def stale_running() -> list[dict]:
    return fetch_all("select id from menu_scans where status in ('queued','ocr_running','structuring','matching',"
                     "'ranking') and updated_at < now() - interval '10 minutes'")
