"""Menu -> structured dishes. Two entry points share one structuring step,
so the typed-menu path (Day 2) and the photo path (Day 3/4) return the same shape."""
from app.core.config import get_settings
from app.providers import docai, llm
from app.schemas.models import Dish

STRUCTURE_PROMPT = (
    "You turn raw restaurant menu text (any Indian language or script, possibly OCR noise) "
    "into structured dishes. Keep the original name, add an English/romanised name, infer "
    "cooking_method and likely_ingredients from Indian culinary knowledge, and veg true/false/null. "
    'Return {"dishes":[{"name":str,"name_original":str|null,"description":str|null,'
    '"cooking_method":str|null,"likely_ingredients":[str],"veg":bool|null,"price":str|null}]}'
)


def from_text(menu_text: str) -> list[Dish]:
    data = llm.chat_json(STRUCTURE_PROMPT, menu_text[:12000],
                         model=get_settings().llm_model_reasoning, temperature=0, max_tokens=3000)
    return [Dish(id=f"d{i}", **{k: v for k, v in d.items() if k in Dish.model_fields})
            for i, d in enumerate(data.get("dishes", []))]


def from_image(image: bytes, filename: str, content_type: str, language: str) -> tuple[list[Dish], str]:
    parsed = docai.parse_image(image, filename=filename, content_type=content_type, language=language)
    return from_text(parsed.text), parsed.text
