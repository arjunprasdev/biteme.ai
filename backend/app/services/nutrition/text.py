"""Name normalisation for dish/ingredient matching.

MERGE NOTE: if the v1 repo already has a normaliser used to fill foods.name_norm (ingest_indb.py),
replace `norm` with it — names must be normalised the same way on both sides."""
from __future__ import annotations

import re
import unicodedata
from app.domain.models import DietPref

_PUNCT = re.compile(r"[^a-z0-9]+")



NOISE = re.compile(r"\b(special|chef'?s|house|signature|spl|regular|full|half|plate|portion|combo|new|classic|"
                   r"homestyle|home style|our|the|with|and|&)\b")
SPELLING = {"panir": "paneer", "chiken": "chicken", "chikken": "chicken", "biriyani": "biryani", "briyani": "biryani",
            "dhal": "dal", "daal": "dal", "roti": "chapati", "phulka": "chapati", "chapathi": "chapati",
            "paratha": "parantha", "parotta": "parotta", "aloo": "potato", "alu": "potato", "gobhi": "gobi",
            "bhindi": "okra", "dosai": "dosa", "idly": "idli", "vadai": "vada", "sambhar": "sambar", "curd": "dahi"}

FRIED = ("pakora", "pakoda", "bhaji", "bajji", "samosa", "puri", "poori", "bhatura", "vada", "fry", "fried",
         "65", "kachori", "chips", "tempura", "cutlet", "manchurian", "crispy", "fritter", "bonda", "murukku",
         "jalebi", "fries", "nuggets", "golgappa", "pani puri")
SWEET = ("halwa", "ladoo", "laddu", "jamun", "kheer", "barfi", "jalebi", "rasgulla", "payasam", "cake", "ice cream",
         "kulfi", "shake", "rabri", "mysore pak", "gajar", "sheera", "kesari", "brownie", "pastry", "dessert", "sweet")
GRILLED = ("tandoori", "tikka", "grilled", "kebab", "kabab", "seekh", "roasted", "bbq")
STEAMED = ("idli", "dhokla", "steamed", "momo", "puttu", "idiyappam", "modak")
CREAMY = ("makhani", "butter", "malai", "korma", "cream", "shahi", "cheese")
NONVEG = ("chicken", "mutton", "fish", "prawn", "shrimp", "keema", "lamb", "beef", "pork", "crab", "meat", "goat",
          # USDA FNDDS / global vocabulary (diet is a hard filter: missing a word would show meat to vegetarians)
          "turkey", "bacon", "ham", "sausage", "salami", "pepperoni", "tuna", "salmon", "sardine", "anchov", "veal",
          "venison", "duck", "goose", "clam", "oyster", "lobster", "squid", "octopus", "calamari", "scallop", "mussel",
          "gelatin", "lard", "bison", "chorizo", "prosciutto", "jerky", "pastrami", "bologna", "frankfurter",
          "hot dog", "liver", "giblet", "tilapia", "catfish", "trout", "haddock", "halibut", "herring", "mackerel",
          "pollock", "pomfret", "rohu", "surimi", "crawfish", "crayfish", "shellfish", "seafood", "steak", "brisket",
          "poultry", "quail", "rabbit", "meatball", "gosht", "boti", "nihari")
EGG = ("egg", "omelette", "omelet", "anda", "bhurji", "mayonnaise", "quiche", "frittata", "meringue", "souffle")
DAIRY = ("paneer", "dahi", "milk", "cheese", "butter", "ghee", "cream", "curd", "lassi", "raita", "malai", "khoa")


def normalise(name: str) -> str:
    s = (name or "").lower()
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = NOISE.sub(" ", s)
    words = [SPELLING.get(w, w) for w in s.split()]
    return " ".join(words).strip()


def _has(s: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf"\b{re.escape(w)}", s) for w in words)


has_any = _has


def derive_tags(name: str) -> list[str]:
    s = normalise(name)
    tags = []
    for tag, words in (("fried", FRIED), ("sweet", SWEET), ("grilled", GRILLED), ("steamed", STEAMED), ("creamy", CREAMY)):
        if _has(s, words):
            tags.append(tag)
    return tags


def derive_diet(name: str) -> DietPref:
    s = normalise(name)
    if _has(s, NONVEG):
        return "nonveg"
    if _has(s, EGG):
        return "eggetarian"
    return "veg"


DIET_ALLOWED = {
    "vegan": {"vegan"},
    "jain": {"vegan", "jain"},
    "veg": {"veg", "vegan", "jain"},
    "eggetarian": {"veg", "vegan", "jain", "eggetarian"},
    "nonveg": {"veg", "vegan", "jain", "eggetarian", "nonveg"},
}


def diet_ok(user_pref: str, dish_diet: str | None, name: str) -> bool:
    dish = dish_diet or derive_diet(name)
    if user_pref == "vegan" and dish == "veg" and _has(normalise(name), DAIRY):
        return False
    if user_pref == "vegan" and dish == "veg":
        return True  # unknown dairy content: allowed but flagged by engine as uncertain
    return dish in DIET_ALLOWED.get(user_pref, DIET_ALLOWED["nonveg"])


def norm(s: str | None) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return _PUNCT.sub(" ", s.lower()).strip()


def words(s: str) -> list[str]:
    return norm(s).split()


def has_phrase(name_norm: str, phrase: str) -> bool:
    return f" {norm(phrase)} " in f" {name_norm} "
