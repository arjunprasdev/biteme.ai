"""Normalise a Document AI Extract result into MenuItemReview dicts.

Values come from `result.items[i]`; per-field confidence and source location from `annotations`. The
annotations shape is not yet confirmed by a live run (B0 s06 PENDING), so three shapes are accepted:
  1. {"items[0].name": {"confidence": 0.93, "sources": [{"page": 1, "bbox": [...]}]}, ...}   (path-keyed)
  2. {"items": [{"name": {"confidence": 0.93, "source": {...}}, ...}]}                      (mirrors result)
  3. [{"path"|"field": "items.0.name", "confidence": 0.93, "source"|"sources": ...}, ...]   (list)
Unknown shapes → no confidence (nothing flagged as low) rather than a guess.
A field is low-confidence when its confidence < BITEME_MENU_LOW_CONF (0.75) or when a numeric field
could not be parsed from the printed text.
"""
from __future__ import annotations

import os
import re
from typing import Any

FIELDS = ("name", "section", "price", "currency", "declared_kcal", "veg_flag", "description")
VEG = {"veg": "veg", "vegetarian": "veg", "v": "veg", "nonveg": "nonveg", "non-veg": "nonveg", "non veg": "nonveg",
       "nv": "nonveg", "egg": "egg", "eggetarian": "egg", "unknown": "unknown"}
_PATH = re.compile(r"^items(?:\[(\d+)\]|\.(\d+))\.(\w+)$")


def low_conf_threshold() -> float:
    return float(os.environ.get("BITEME_MENU_LOW_CONF", "0.75"))


def _num(v: Any) -> tuple[float | None, bool]:
    """(value, parse_failed)."""
    if v is None or v == "":
        return None, False
    if isinstance(v, (int, float)):
        return (float(v), False) if v >= 0 else (None, True)
    m = re.search(r"\d+(?:[.,]\d{1,2})?", str(v).replace(",", ""))
    return (float(m.group(0)), False) if m else (None, True)


def _ann_entry(v: Any) -> tuple[float | None, Any]:
    if not isinstance(v, dict):
        return None, None
    c = v.get("confidence", v.get("score"))
    try:
        c = float(c) if c is not None else None
    except (TypeError, ValueError):
        c = None
    src = v.get("sources") if v.get("sources") is not None else v.get("source")
    return c, src


def _annotations(ann: Any) -> dict[tuple[int, str], tuple[float | None, Any]]:
    out: dict[tuple[int, str], tuple[float | None, Any]] = {}
    if isinstance(ann, dict) and isinstance(ann.get("items"), list):                   # shape 2
        for i, row in enumerate(ann["items"]):
            if isinstance(row, dict):
                for f, v in row.items():
                    out[(i, f)] = _ann_entry(v)
    elif isinstance(ann, dict):                                                           # shape 1
        for k, v in ann.items():
            m = _PATH.match(str(k))
            if m:
                out[(int(m.group(1) or m.group(2)), m.group(3))] = _ann_entry(v)
    elif isinstance(ann, list):                                                           # shape 3
        for v in ann:
            if isinstance(v, dict):
                m = _PATH.match(str(v.get("path") or v.get("field") or ""))
                if m:
                    out[(int(m.group(1) or m.group(2)), m.group(3))] = _ann_entry(v)
    return out


def normalize_extract(raw: dict, page_no: int, max_items: int = 150) -> list[dict]:
    result = raw.get("result") if isinstance(raw.get("result"), dict) else raw
    rows = (result or {}).get("items") or []
    ann = _annotations(raw.get("annotations"))
    thr = low_conf_threshold()
    out = []
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            continue
        name = re.sub(r"\s+", " ", str(r.get("name") or "")).strip(" .-–:·")
        if len(name) < 2:
            continue
        conf: dict[str, float] = {}
        low: list[str] = []
        loc = None
        for f in FIELDS:
            c, src = ann.get((i, f), (None, None))
            if c is not None:
                conf[f] = round(max(0.0, min(1.0, c)), 3)
                if c < thr and r.get(f) not in (None, ""):
                    low.append(f)
            if f == "name" and src is not None:
                loc = src if isinstance(src, dict) else {"sources": src}
        price, bad_p = _num(r.get("price"))
        kcal, bad_k = _num(r.get("declared_kcal"))
        if kcal is not None and not 5 <= kcal <= 5000:
            kcal, bad_k = None, True                       # a printed "kcal" outside sane bounds is not trusted
        for f, bad in (("price", bad_p), ("declared_kcal", bad_k)):
            if bad and f not in low:
                low.append(f)
        veg = VEG.get(str(r.get("veg_flag") or "").strip().lower()) if r.get("veg_flag") else None
        cur = str(r.get("currency") or "").strip().upper()[:3] or None
        if cur in ("RS", "RS.", "₹"):
            cur = "INR"
        out.append({"page_no": page_no, "name": name[:120], "section": (str(r["section"]).strip()[:80] or None)
                    if r.get("section") else None, "price": price, "currency": cur or ("INR" if price else None),
                    "declared_kcal": kcal, "veg_flag": veg,
                    "description": (str(r["description"]).strip()[:300] or None) if r.get("description") else None,
                    "source_location": loc, "confidence": conf, "low_confidence_fields": low})
        if len(out) >= max_items:
            break
    return out
