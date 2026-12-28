"""Menu images and scoring shared by the Document AI and Gemma 4 spikes."""
from __future__ import annotations

import json
import mimetypes
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

from spikes._common import load_json

MENU_SCHEMA: dict[str, Any] = load_json("menu_extract_schema.json")
MATCH = 85  # rapidfuzz token_sort_ratio for "same dish name"


def menu_images(paths: list[str] | None) -> list[Path]:
    if paths:
        return [Path(p) for p in paths]
    from spikes.fixtures.make_menus import ensure_menus
    return ensure_menus()


def mime(path: Path) -> str:
    return mimetypes.guess_type(path.name)[0] or "image/jpeg"


def ground_truth(path: Path) -> list[dict[str, Any]] | None:
    expected = path.parent / "expected.json"
    if not expected.exists():
        return None
    return json.loads(expected.read_text(encoding="utf-8")).get(path.name)


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def score_items(items: list[dict[str, Any]], truth: list[dict[str, Any]]) -> dict[str, Any]:
    """Name recall/precision plus price, kcal and veg-flag accuracy on matched dishes."""
    matched: list[tuple[dict, dict]] = []
    used: set[int] = set()
    for t in truth:
        best, best_i = 0.0, None
        for i, it in enumerate(items):
            if i in used:
                continue
            s = fuzz.token_sort_ratio(str(t["name"]).lower(), str(it.get("name", "")).lower())
            if s > best:
                best, best_i = s, i
        if best_i is not None and best >= MATCH:
            used.add(best_i)
            matched.append((t, items[best_i]))

    def rate(pairs: list[tuple[dict, dict]], ok: Any) -> float | None:
        return round(sum(1 for p in pairs if ok(*p)) / len(pairs), 3) if pairs else None

    with_kcal = [(t, i) for t, i in matched if t.get("declared_kcal")]
    return {
        "truth": len(truth), "returned": len(items), "matched": len(matched),
        "name_recall": round(len(matched) / len(truth), 3) if truth else None,
        "name_precision": round(len(matched) / len(items), 3) if items else None,
        "price_accuracy": rate(matched, lambda t, i: _number(i.get("price")) == _number(t["price"])),
        "kcal_accuracy": rate(with_kcal, lambda t, i: _number(i.get("declared_kcal")) == _number(t["declared_kcal"])),
        "veg_flag_accuracy": rate(matched, lambda t, i: i.get("veg_flag") == t["veg_flag"]),
        "section_accuracy": rate(matched, lambda t, i: fuzz.token_sort_ratio(
            str(t["section"]).lower(), str(i.get("section", "")).lower()) >= 70),
        "missed": [t["name"] for t in truth if all(t is not m[0] for m in matched)],
    }


def name_recall(reference: list[str], candidate: list[str]) -> float | None:
    if not reference:
        return None
    hits = sum(1 for r in reference if any(fuzz.token_sort_ratio(r.lower(), c.lower()) >= MATCH for c in candidate))
    return round(hits / len(reference), 3)
