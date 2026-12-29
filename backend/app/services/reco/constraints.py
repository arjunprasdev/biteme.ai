"""Hard filters (G14): diet preference, allergies, avoided foods. Deterministic keyword + family rules over
the dish name, its family and (when known) its recipe ingredient names. A match removes the dish; NO match
is not a safety guarantee — every list carries ALLERGEN_DISCLAIMER."""
from __future__ import annotations

from app.services.nutrition.text import has_phrase, norm

ALLERGEN_DISCLAIMER = ("Diet and allergen filters use dish names and known recipes; they are not a safety "
                       "guarantee. Check with the restaurant or recipe if you have an allergy.")

NONVEG_FAMILIES = {"chicken_dish", "meat_dish", "fish_dish"}
EGG_FAMILIES = {"egg_dish"}
NONVEG_WORDS = ["chicken", "murgh", "mutton", "lamb", "goat", "keema", "beef", "pork", "bacon", "ham", "fish",
                "prawn", "shrimp", "crab", "meen", "machli", "salmon", "tuna", "nihari", "rogan josh", "pepperoni"]
EGG_WORDS = ["egg", "omelette", "omelet", "bhurji", "frittata", "mayonnaise"]
DAIRY_WORDS = ["paneer", "curd", "dahi", "yogurt", "yoghurt", "raita", "lassi", "buttermilk", "chaas", "ghee",
               "butter", "cheese", "milk", "cream", "kheer", "kulfi", "ice cream", "malai", "shrikhand",
               "rasmalai", "payasam", "latte", "cappuccino", "milkshake", "khoa", "khoya"]
JAIN_WORDS = ["onion", "garlic", "potato", "aloo", "carrot", "beetroot", "radish", "ginger", "yam", "mushroom"]
ALLERGEN_WORDS = {
    "milk": DAIRY_WORDS, "dairy": DAIRY_WORDS, "lactose": DAIRY_WORDS,
    "peanut": ["peanut", "groundnut", "moongphali"],
    "tree_nut": ["cashew", "kaju", "almond", "badam", "walnut", "pistachio", "pista", "hazelnut"],
    "nuts": ["peanut", "groundnut", "cashew", "kaju", "almond", "badam", "walnut", "pistachio"],
    "gluten": ["wheat", "atta", "maida", "roti", "chapati", "chapatti", "naan", "paratha", "puri", "bread", "pav",
               "pasta", "noodles", "pizza", "sandwich", "burger", "semolina", "rava", "suji", "upma", "barley",
               "phulka", "kulcha", "bhatura", "ramen", "soba", "udon", "penne", "spaghetti", "macaroni", "fusilli",
               "lasagna", "semiya", "vermicelli", "sevai", "dalia", "biscuit", "cake", "momo", "samosa", "kachori"],
    "wheat": ["wheat", "atta", "maida", "roti", "chapati", "naan", "paratha", "bread", "pasta", "pizza"],
    # B4: more wheat dishes (golden suite found ramen / penne / phulka passing a gluten allergy)
    "egg": EGG_WORDS, "fish": ["fish", "meen", "machli", "salmon", "tuna", "anchovy"],
    "shellfish": ["prawn", "shrimp", "crab", "lobster"], "soy": ["soy", "soya", "tofu", "edamame"],
    "sesame": ["sesame", "til", "gingelly"], "mustard": ["mustard", "sarson"],
}


def _hit(texts: list[str], words: list[str]) -> str | None:
    for t in texts:
        for w in words:
            if has_phrase(t, w):
                return w
    return None


# B4: family-level allergen exclusion (conservative: e.g. rice noodles are also excluded for gluten —
# a false "no" is acceptable for an allergy, a false "yes" is not).
ALLERGEN_FAMILIES = {
    "gluten": {"noodles", "pasta", "pizza", "sandwich", "bread", "bread_flat"},
    "wheat": {"noodles", "pasta", "pizza", "sandwich", "bread", "bread_flat"},
    "milk": {"paneer_curry", "yogurt"}, "dairy": {"paneer_curry", "yogurt"}, "lactose": {"paneer_curry", "yogurt"},
    "egg": {"egg_dish"}, "fish": {"fish_dish"},
}


def violation(name: str, family: str | None, *, diet_pref: str, allergies: list[str], avoided: list[str],
              food_diet: str | None = None, ingredients: list[str] | None = None,
              veg_flag: str | None = None) -> str | None:
    """Returns a human reason when the dish must be excluded, else None."""
    texts = [norm(name)] + [norm(i) for i in (ingredients or [])]
    nonveg = (family in NONVEG_FAMILIES or food_diet == "nonveg" or veg_flag == "nonveg"
              or _hit(texts, NONVEG_WORDS) is not None)
    egg = (family in EGG_FAMILIES or food_diet == "eggetarian" or veg_flag == "egg"
           or _hit(texts, EGG_WORDS) is not None)
    if diet_pref in ("veg", "eggetarian", "vegan", "jain") and nonveg:
        return f"contains meat or fish (your diet: {diet_pref})"
    if diet_pref in ("veg", "vegan", "jain") and egg:
        return f"contains egg (your diet: {diet_pref})"
    if diet_pref == "vegan" and food_diet in ("veg", "eggetarian", "nonveg"):
        return "may contain dairy (not marked vegan)"
    if diet_pref == "vegan":
        w = _hit(texts, DAIRY_WORDS)
        if w:
            return f"contains dairy ({w}) — vegan"
    if diet_pref == "jain":
        w = _hit(texts, JAIN_WORDS)
        if w:
            return f"contains {w} — Jain"
    for a in allergies:
        key = norm(a).replace(" ", "_")
        words = ALLERGEN_WORDS.get(key) or ALLERGEN_WORDS.get(key.rstrip("s")) or [norm(a)]
        w = _hit(texts, words)
        if w:
            return f"may contain {a} ({w})"
        fams = ALLERGEN_FAMILIES.get(key) or ALLERGEN_FAMILIES.get(key.rstrip("s")) or set()
        if family in fams:
            return f"may contain {a} ({family.replace('_', ' ')})"
    for av in avoided:
        if av and _hit(texts, [norm(av)]):
            return f"you avoid {av}"
    return None
