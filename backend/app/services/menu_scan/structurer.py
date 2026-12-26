"""OCR text of one menu page -> structured items (105B)."""
from app.core.config import get_settings
from app.providers import llm

PROMPT = (
    "You read OCR text from an Indian restaurant menu page (any language or script, may contain OCR noise). "
    "Extract every orderable dish. Skip headings, taxes, timings, phone numbers. For each dish return: "
    "name_raw (as printed), name_en (common English/romanised name), section (menu heading or null), "
    "description (or null), price (as printed or null), declared_kcal (integer ONLY if the menu prints calories, "
    "else null), declared_serving (or null), veg (true/false from markers or obvious ingredients, null if unsure), "
    "cooking_method (fried/tandoor/grilled/gravy/steamed/baked/raw/null). "
    'Return {"items":[...]}.'
)


def structure_page(ocr_text: str) -> list[dict]:
    if not ocr_text.strip():
        return []
    data = llm.chat_json(PROMPT, ocr_text[:12000], model=get_settings().llm_model_reasoning,
                         temperature=0, max_tokens=4000)
    items = []
    for d in data.get("items", []):
        if not (d.get("name_raw") or d.get("name_en")):
            continue
        d["name_raw"] = d.get("name_raw") or d.get("name_en")
        k = d.get("declared_kcal")
        d["declared_kcal"] = int(k) if isinstance(k, (int, float)) or (isinstance(k, str) and k.isdigit()) else None
        items.append(d)
    return items
