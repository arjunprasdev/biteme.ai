"""Deterministic dish classification: role, family, cuisine and course from the dish name. No model involved.

Rules are matched against the normalised name (app.services.nutrition.text.normalise, so "roti" is "chapati",
"paratha" is "parantha", "aloo" is "potato", "curd" is "dahi"). FAMILY_RULES are ordered and the first match wins,
so specific patterns ("pav bhaji", "fried rice", "masala dosa") come before generic ones ("pav", "rice", "masala").
Unmatched names fall back to the dataset category (CATEGORY_RULES, USDA WWEIA), else family "other" and no role.
The tables are documented in docs/CONTRACTS.md §11; change them
here and re-run `python -m scripts.classify_foods --all`.

Roles follow DishRole (main, carb_base, side, accompaniment, beverage, dessert, snack, ingredient, condiment); the
combo composer (B4) uses them so a condiment or accompaniment is never recommended on its own."""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.domain.models import DishRole
from app.services.nutrition.text import normalise

# (role, family, pattern) — first match wins.
FAMILY_RULES: list[tuple[DishRole, str, str]] = [
    ("main", "street_main", r"\b(pav bhaji|chole bhature|chole bhatura|misal pav|puri bhaji|poori bhaji|chole kulche)\b"),
    ("snack", "snack", r"\b(vada pav|dabeli|kathi roll)\b"),
    ("condiment", "chutney", r"\b(chutney|pickle|achar|thokku|ketchup|sauce|dip|mayonnaise|mayo|relish|podi|salsa)\b"),
    ("condiment", "papad", r"\b(papad|papadum|pappad|appalam)\b"),
    ("accompaniment", "raita", r"\b(raita|pachadi|tzatziki)\b"),
    ("beverage", "beverage", r"\b(tea|chai|coffee|juice|lassi|shake|milkshake|smoothie|sherbet|sharbat|soda|lemonade|"
                             r"buttermilk|chaas|mocktail|drink|kadha|thandai|panna|falooda|cocoa|latte|cappuccino)\b"),
    ("dessert", "dessert", r"\b(halwa|halva|ladoo|laddu|ladu|jamun|kheer|payasam|barfi|burfi|rasgulla|rasmalai|jalebi|"
                           r"kulfi|ice cream|cake|pudding|pastry|brownie|cookies?|biscuits?|pie|custard|mousse|sandesh|"
                           r"peda|mysore pak|gajar|sheera|kesari|shrikhand|modak|chikki|tart|doughnut|donut|muffin|"
                           r"cupcake|sweet|dessert|candy|chocolate)\b"),
    ("main", "biryani", r"\b(biryani|biriyani|briyani|tehri)\b"),
    ("main", "pulao", r"\b(pulao|pulav|pilaf|fried rice)\b"),
    ("main", "khichdi", r"\b(khichdi|khichri|khichadi|pongal|bisi bele)\b"),
    ("carb_base", "rice", r"^(plain |steamed |boiled |white |brown |basmati |jeera |cooked )*rice\b"
                          r"(?!.*\b(fried|pulao|biryani|pudding|cake|noodles?)\b)"),
    ("main", "rice_dish", r"\brice\b"),
    ("main", "pizza", r"\bpizza\b"),
    ("main", "pasta_noodles", r"\b(pasta|spaghetti|penne|macaroni|lasagna|lasagne|fettuccine|ravioli|noodles?|"
                              r"chowmein|chow mein|hakka|ramen|lo mein|pad thai|maggi)\b"),
    ("main", "burger", r"\b(burger|hamburger|cheeseburger)\b"),
    ("main", "sandwich_wrap", r"\b(sandwich|wrap|roll|frankie|burrito|taco|quesadilla|sub|hot dog|shawarma|panini)\b"),
    ("main", "tiffin", r"\b(dosa|dosai|idli|idly|uttapam|uthappam|appam|idiyappam|pesarattu|upma|uppuma|poha|aval|"
                       r"dhokla|handvo|khandvi|thalipeeth|puttu|paniyaram|adai|sevai)\b"),
    ("main", "stuffed_bread", r"\b(potato|gobi|paneer|methi|mooli|keema|onion|egg|dal) (parantha|kulcha)\b"),
    ("carb_base", "bread", r"\b(chapati|parantha|naan|nan|kulcha|puri|poori|bhatura|thepla|bhakri|rotla|luchi|bread|"
                           r"toast|bun|pav|pita|tortilla|bagel)\b"),
    ("main", "dal", r"\b(dal|dhal|daal|sambar|sambhar|rajma|chole|chhole|chana|chickpeas?|lentils?|kadhi|usal|"
                    r"misal|amti|dalma|ghugni|beans and rice)\b"),
    ("side", "soup", r"\b(soup|shorba|rasam|saaru|broth|chowder|bisque)\b"),
    ("side", "salad", r"\b(salad|kachumber|koshimbir|kosambari|slaw)\b"),
    ("snack", "snack", r"\b(samosa|pakora|pakoda|bajji|vada|vadai|bonda|cutlet|kachori|chaat|pani puri|golgappa|"
                       r"bhel|sev|namkeen|chips|fries|nuggets|murukku|mathri|khakhra|spring roll|momos?|dumplings?|"
                       r"popcorn|crackers|pretzels?|onion bhaji)\b"),
    ("main", "egg", r"\b(omelette|omelet|bhurji|scrambled|boiled egg|fried egg|egg curry|anda)\b"),
    ("main", "cereal", r"\b(oats|oatmeal|porridge|cereal|granola|muesli|daliya|dalia|cornflakes)\b"),
    ("main", "curry", r"\b(curry|masala|korma|makhani|kofta|bharta|kadai|kadhai|do pyaza|vindaloo|saag|palak|paneer|"
                      r"chicken|mutton|lamb|fish|prawns?|shrimp|keema|gosht|meat|tikka|tandoori|kebab|kabab|stew|"
                      r"chettinad|xacuti|rogan josh|haleem|manchurian|chilli)\b"),
    ("side", "vegetable", r"\b(sabzi|sabji|subzi|poriyal|thoran|avial|aviyal|kootu|palya|fry|stir fry|bhaji|"
                          r"vegetables?|okra|cabbage|beans|potato|potatoes|gobi|cauliflower|brinjal|baingan|spinach)\b"),
    ("accompaniment", "dairy", r"\b(dahi|yogurt|yoghurt)\b"),
    ("snack", "fruit", r"\b(apples?|bananas?|mangoe?s?|oranges?|grapes|papaya|guava|pineapple|watermelon|melon|"
                       r"pomegranate|berries|strawberr(y|ies)|fruit|chikoo|sapota)\b"),
    ("snack", "nuts", r"\b(almonds|cashews?|peanuts|walnuts|pistachios?|nuts|trail mix|seeds)\b"),
]

CUISINE_RULES: list[tuple[str, str]] = [
    ("indo_chinese", r"\b(manchurian|hakka|chowmein|chow mein|schezwan|szechuan|chilli chicken|chilli paneer|"
                     r"fried rice|spring roll|momos?)\b"),
    ("west_indian", r"\b(dhokla|thepla|khandvi|handvo|pav bhaji|vada pav|misal|poha|undhiyu|dabeli|thalipeeth|"
                    r"shrikhand|modak|amti|usal)\b"),
    ("south_indian", r"\b(dosa|dosai|idli|idly|uttapam|appam|sambar|sambhar|rasam|avial|aviyal|poriyal|thoran|kootu|"
                     r"pongal|upma|bisi bele|puttu|chettinad|payasam|vada|vadai|idiyappam|pesarattu|kosambari|"
                     r"pachadi|bonda|paniyaram)\b"),
    ("east_indian", r"\b(luchi|ghugni|dalma|rasgulla|sandesh|litti|rasmalai)\b"),
    ("north_indian", r"\b(paneer|makhani|naan|kulcha|rajma|chole|parantha|tandoori|tikka|korma|kofta|lassi|bhatura|"
                     r"saag|kadhi|biryani)\b"),
    ("italian", r"\b(pizza|pasta|spaghetti|lasagna|lasagne|risotto|penne|ravioli|fettuccine)\b"),
    ("mexican", r"\b(taco|burrito|quesadilla|nachos|enchilada|salsa)\b"),
    ("middle_eastern", r"\b(shawarma|falafel|hummus|pita)\b"),
    ("american", r"\b(burger|hamburger|hot dog|fries|bagel|pancakes?|waffles?|nuggets|macaroni and cheese)\b"),
]
DEFAULT_CUISINE = {"indb": "indian", "usda": "global"}
# Fallback when the name matches nothing: the dataset's own food category (USDA WWEIA / FDC food category), so
# "Milk, NFS" is a beverage and "Cheddar cheese" an ingredient rather than family "other". First match wins.
CATEGORY_RULES: list[tuple[DishRole, str, str]] = [
    ("beverage", "beverage", r"\b(milk|drinks?|juice|beverages?|coffee|tea|water|soft drinks|smoothies|beer|wine|"
                             r"liquor|formula)\b"),
    ("dessert", "dessert", r"\b(cakes|pies|cookies|brownies|doughnuts|candy|ice cream|pudding|gelatins|sweet)"),
    ("condiment", "condiment", r"\b(condiments|dressings|sauces|dips|jams|sugars|syrups|margarine|butter|"
                               r"mayonnaise|olives|fats and oils|spices and herbs)\b"),
    ("snack", "snack", r"\b(chips|popcorn|pretzels|crackers|snack|cereal bars|nutrition bars)\b"),
    ("snack", "fruit", r"\b(fruits?|apples|bananas|grapes|berries|melons|pears|pineapple|mango)\b"),
    ("snack", "nuts", r"\bnuts and seeds\b"),
    ("main", "cereal", r"\b(cereal|oatmeal|grits)\b"),
    ("carb_base", "bread", r"\b(breads|rolls|buns|bagels|tortillas|biscuits|pancakes|baked products)\b"),
    ("carb_base", "rice", r"^rice$"),
    ("main", "mixed_dish", r"\b(mixed dishes|sandwiches|burgers|pizza|burritos|soups|meals|entrees)\b"),
    ("side", "vegetable", r"\b(vegetables?|potatoes|tomatoes|carrots|broccoli|spinach|lettuce|beans|cabbage|onions|"
                          r"corn|legume)\b"),
    ("ingredient", "protein", r"\b(beef|pork|lamb|chicken|turkey|fish|shellfish|eggs|meats|poultry|sausages|"
                              r"frankfurters|bacon|finfish|cheese|yogurt)\b"),
]
# A condiment/side word names the dish only when nothing dish-like is present: "mint chutney" is a condiment,
# "spaghetti with tomato sauce" and "paneer tikka with mint chutney" are mains.
MINOR_FAMILIES = {"chutney", "papad", "raita", "dairy", "fruit", "nuts", "vegetable"}
COURSE_BY_ROLE = {"dessert": "dessert", "beverage": "beverage", "snack": "snack", "condiment": "accompaniment",
                  "accompaniment": "accompaniment", "main": "main_course", "carb_base": "main_course",
                  "side": "main_course", "ingredient": "ingredient"}
_FAMILY = [(role, family, re.compile(p)) for role, family, p in FAMILY_RULES]
_CATEGORY = [(role, family, re.compile(p, re.I)) for role, family, p in CATEGORY_RULES]
_CUISINE = [(cuisine, re.compile(p)) for cuisine, p in CUISINE_RULES]


@dataclass(frozen=True)
class Classification:
    role: DishRole | None
    family: str
    cuisine: str | None
    course: str | None


def classify(name: str, *, source: str | None = None, category: str | None = None) -> Classification:
    text = normalise(name)
    matches = [(r, f) for r, f, rx in _FAMILY if rx.search(text)]
    if not matches and category:
        matches = [(r, f) for r, f, rx in _CATEGORY if rx.search(category.strip())][:1]
    role, family = matches[0] if matches else (None, "other")
    if role in ("condiment", "accompaniment"):
        role, family = next(((r, f) for r, f in matches if f not in MINOR_FAMILIES), (role, family))
    cuisine = next((c for c, rx in _CUISINE if rx.search(text)), DEFAULT_CUISINE.get(source or ""))
    return Classification(role, family, cuisine, COURSE_BY_ROLE.get(role) if role else None)
