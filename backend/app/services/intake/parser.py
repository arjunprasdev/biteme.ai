"""Free text / transcript -> structured meal items with nutrition and provenance.
"2 roti, a katori of dal and some curd" -> [{chapati x2}, {dal 150 g}, {dahi 100 g}]"""
from __future__ import annotations

import logging
import re

from app.db.repos import Repos
from app.domain.models import Nutrition, ParsedItem
from app.providers.sarvam import SarvamClient
from app.services.nutrition.matcher import DEFAULT_SERVING_G, best_match, estimate, food_nutrition

log = logging.getLogger("intake.parser")

UNIT_G = {"katori": 150, "bowl": 200, "cup": 200, "glass": 250, "plate": 300, "tbsp": 15, "tsp": 5,
          "spoon": 15, "slice": 30, "g": 1, "gram": 1, "grams": 1, "ml": 1}
WORD_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "half": 0.5, "some": 1, "few": 2}

PARSE_SYSTEM = (
    "Extract foods a person says they ate. Return JSON {\"items\": [{\"name\": str (dish name in English, "
    "singular, e.g. 'chapati', 'dal tadka'), \"quantity\": number, \"unit\": one of [piece, katori, bowl, cup, "
    "glass, plate, tbsp, slice, g, ml, serving]}], \"slot\": one of [breakfast, lunch, snack, dinner] or null}. "
    "Split combined meals into separate items. Do not invent items that were not mentioned.")


def heuristic_parse(text: str) -> list[dict]:
    parts = re.split(r",|\band\b|\+|\bwith\b|\n", text.lower())
    out = []
    for p in parts:
        p = p.strip(" .")
        if not p:
            continue
        m = re.match(r"^(\d+(?:\.\d+)?|a|an|one|two|three|four|half|some|few)\s+(?:(katori|bowl|cup|glass|plate|tbsp|"
                     r"tsp|spoon|slice|g|grams?|ml|serving)s?\s+)?(?:of\s+)?(.+)$", p)
        if m:
            q = m.group(1)
            qty = float(q) if q[0].isdigit() else WORD_NUM.get(q, 1)
            out.append({"name": m.group(3).strip(), "quantity": qty, "unit": m.group(2) or "serving"})
        else:
            out.append({"name": p, "quantity": 1, "unit": "serving"})
    return out


def grams_for(qty: float, unit: str, serving_g: float) -> float:
    unit = (unit or "serving").lower().rstrip("s") if unit not in ("g", "ml") else unit
    if unit in ("serving", "piece", "portion"):
        return qty * serving_g
    return qty * UNIT_G.get(unit, serving_g)


async def parse_meal_text(repos: Repos, sarvam: SarvamClient | None, text: str) -> tuple[list[ParsedItem], str | None]:
    text = (text or "").strip()[:600]
    if not text:
        return [], None
    raw, slot = None, None
    if sarvam is not None:
        try:
            data = await sarvam.chat_json(PARSE_SYSTEM, text, max_tokens=600)
            raw = data.get("items") if isinstance(data, dict) else None
            slot = data.get("slot") if isinstance(data, dict) else None
        except Exception as error:  # noqa: BLE001
            log.warning("llm parse failed, using heuristic", extra={"data": {"err": str(error)}})
    if not raw:
        raw = heuristic_parse(text)
    items: list[ParsedItem] = []
    unmatched: list[tuple[int, dict]] = []
    for r in raw[:15]:
        name = str(r.get("name") or "").strip()
        if not name:
            continue
        qty = float(r.get("quantity") or 1)
        unit = str(r.get("unit") or "serving")
        m = await best_match(repos, name)
        if m:
            sg = float(m.food.get("serving_g") or DEFAULT_SERVING_G)
            if unit.lower() in ("serving", "piece", "portion"):
                grams = round(qty * sg) if m.food.get("serving_g") is not None else None
                servings = round(qty, 2)
                nutrition = food_nutrition(m.food).scaled(qty)
            else:
                grams = round(grams_for(qty, unit, sg))
                servings = round(grams / sg, 2)
                nutrition = food_nutrition(m.food, grams)
            items.append(ParsedItem(name=name, matched_name=m.food["name"], food_id=m.food["id"],
                                    servings=servings, quantity_g=grams,
                                    serving_desc=m.food.get("serving_desc"), nutrition=nutrition,
                                    provenance="indb" if m.food.get("source") == "indb" else "demo",
                                    confidence=round(min(0.9, 0.5 + 0.4 * m.score), 2)))
        else:
            items.append(ParsedItem(name=name, servings=qty, nutrition=Nutrition(), provenance="estimate", confidence=0))
            unmatched.append((len(items) - 1, {"qty": qty, "unit": unit}))
    if unmatched and sarvam is not None:
        est = await estimate(sarvam, [items[i].name for i, _ in unmatched])
        by_name = {e.name: e for e in est}
        for i, q in unmatched:
            e = by_name.get(items[i].name)
            if e:
                sg = e.serving_g or DEFAULT_SERVING_G
                estimated_grams = grams_for(q["qty"], q["unit"], sg)
                f = estimated_grams / sg
                items[i] = ParsedItem(name=items[i].name, matched_name=None, servings=round(f, 2), quantity_g=round(estimated_grams),
                                      serving_desc=e.serving_desc, nutrition=e.nutrition.scaled(f),
                                      provenance="estimate", confidence=0.4)
    return items, slot if slot in ("breakfast", "lunch", "snack", "dinner") else None
