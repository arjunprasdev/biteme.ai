"""menu_items persistence for the review flow (B5).

* `seed_from_review(conn, user, scan, items)` — first time the review card is built: one row per extracted
  item (page_no, extract_confidence, source_location, veg_flag, declared). Re-running returns existing rows.
* `apply_edits(conn, user, scan, edits)` — the user's list is the truth: rows with a known menu_item_id are
  updated (user_edited=true only when a field changed), new items are inserted (user_edited=true), rows the
  user removed are deleted. Returns the items in the user's order, each with its menu_item_id.
* `record_match(conn, user, item, resolution)` — nutrition, provenance, food_id, resolution_id after matching.
"""
from __future__ import annotations

from uuid import UUID

from psycopg.types.json import Jsonb

EDITABLE = ("name", "section", "price", "declared_kcal", "veg_flag", "page_no")
VEG = {"veg", "nonveg", "egg", "unknown"}


def _declared(it: dict) -> dict | None:
    return {"kcal": it["declared_kcal"]} if it.get("declared_kcal") is not None else None


def _row_to_item(r: dict) -> dict:
    return {"menu_item_id": str(r["id"]), "page_no": r["page_no"] or 1, "name": r["name"], "section": r["section"],
            "price": float(r["price"]) if r["price"] is not None else None,
            "currency": (r["declared"] or {}).get("currency") if isinstance(r["declared"], dict) else None,
            "declared_kcal": (r["declared"] or {}).get("kcal") if isinstance(r["declared"], dict) else None,
            "veg_flag": r["veg_flag"], "confidence": r["extract_confidence"] or {},
            "low_confidence_fields": (r["declared"] or {}).get("low_confidence_fields", [])
            if isinstance(r["declared"], dict) else []}


def _insert(conn, user_id, scan_id, it: dict, edited: bool) -> dict:
    decl = {**(_declared(it) or {}), "currency": it.get("currency"),
            "low_confidence_fields": it.get("low_confidence_fields") or []}
    return conn.execute(
        """insert into public.menu_items (scan_id, user_id, name, section, price, description, declared, page_no,
                                         extract_confidence, source_location, veg_flag, user_edited)
           values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning *""",
        (scan_id, user_id, it["name"], it.get("section"), it.get("price"), it.get("description"), Jsonb(decl),
         it.get("page_no") or 1, Jsonb(it.get("confidence") or {}),
         Jsonb(it["source_location"]) if it.get("source_location") is not None else None,
         it.get("veg_flag") if it.get("veg_flag") in VEG else None, edited)).fetchone()


def _rows(conn, user_id, scan_id) -> list[dict]:
    return conn.execute("""select * from public.menu_items where scan_id = %s and user_id = %s
                           order by page_no nulls last, ctid""", (scan_id, user_id)).fetchall()


def seed_from_review(conn, user_id: UUID, scan_id: str, items: list[dict]) -> list[dict]:
    existing = _rows(conn, user_id, scan_id)
    if existing:
        return [_row_to_item(r) for r in existing]
    out = []
    for it in items:
        r = _insert(conn, user_id, scan_id, it, edited=False)
        out.append({**it, "menu_item_id": str(r["id"])})
    return out


def apply_edits(conn, user_id: UUID, scan_id: str, edits: list[dict]) -> list[dict]:
    rows = {str(r["id"]): r for r in _rows(conn, user_id, scan_id)}
    keep, out = set(), []
    for it in edits:
        mid = str(it["menu_item_id"]) if it.get("menu_item_id") else None
        if mid and mid in rows:
            cur = _row_to_item(rows[mid])
            changed = any(cur.get(f) != it.get(f) for f in EDITABLE if f in it)
            decl = {**(rows[mid]["declared"] or {}), "kcal": it.get("declared_kcal"), "currency": it.get("currency")}
            conn.execute(
                """update public.menu_items set name = %s, section = %s, price = %s, declared = %s, page_no = %s,
                          veg_flag = %s, user_edited = user_edited or %s where id = %s and user_id = %s""",
                (it["name"], it.get("section"), it.get("price"), Jsonb(decl), it.get("page_no") or 1,
                 it.get("veg_flag") if it.get("veg_flag") in VEG else None, changed, mid, user_id))
            keep.add(mid)
            out.append({**it, "menu_item_id": mid})
        else:
            r = _insert(conn, user_id, scan_id, it, edited=True)
            keep.add(str(r["id"]))
            out.append({**it, "menu_item_id": str(r["id"])})
    gone = [m for m in rows if m not in keep]
    if gone:
        conn.execute("delete from public.menu_items where id = any(%s::uuid[]) and user_id = %s", (gone, user_id))
    return out


def record_match(conn, user_id: UUID, menu_item_id: str | None, res) -> None:
    if not menu_item_id:
        return
    n = res.nutrition
    conn.execute(
        """update public.menu_items set food_id = %s, match_score = %s, nutrition = %s, provenance = %s,
                  resolution_id = %s where id = %s and user_id = %s""",
        (res.food_id, round(res.match_score, 3) if res.match_score is not None else None,
         Jsonb(n.model_dump(mode="json")), n.provenance if isinstance(n.provenance, str) else n.provenance.value,
         res.resolution_id, menu_item_id, user_id))


def menu_source_id(conn, restaurant: str | None, region_key: str | None) -> int:
    """nutrient_sources row (kind='menu') cited by declared values from this scan."""
    title = f"Menu: {restaurant}" if restaurant else "Printed menu (scan)"
    r = conn.execute("""select id from public.nutrient_sources where kind = 'menu' and title = %s
                          and region_key is not distinct from %s limit 1""", (title, region_key)).fetchone()
    if r:
        return r["id"]
    return conn.execute("""insert into public.nutrient_sources (kind, publisher, title, region_key, attribution)
                           values ('menu', %s, %s, %s, %s) returning id""",
                        (restaurant, title, region_key, f"Printed on the menu{f' at {restaurant}' if restaurant else ''}")
                        ).fetchone()["id"]
