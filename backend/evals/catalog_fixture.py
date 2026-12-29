"""SYNTHETIC demo catalog for the B4 golden suite and tests (source='demo', provenance 'demo').

Values are rounded typical per-serving figures written by hand for testing ranking RULES (combos,
anchor order, diet filters, location priors). They are NOT reference nutrition data and must never be
loaded into production. Real runs use the INDB/USDA ingest (HANDOFF-B2).
"""
from __future__ import annotations

# name, family, role, diet, region_states, serving_g, kcal, protein, carbs, fat, fibre
FOODS = [
    ("Dal tadka", "dal", "main", "veg", [], 150, 165, 7.5, 20, 6, 4),
    ("Moong dal", "dal", "main", "vegan", [], 150, 140, 8, 19, 3.5, 4),
    ("Sambar", "dal", "main", "vegan", ["KA", "TN", "KL"], 150, 120, 5, 16, 4, 4),
    ("Rasam", "dal", "main", "vegan", ["KA", "TN"], 150, 60, 2, 9, 2, 1.5),
    ("Rajma", "dal", "main", "vegan", ["PB", "DL"], 150, 190, 9, 26, 5, 7),
    ("Chole", "dal", "main", "vegan", ["PB", "DL"], 150, 210, 9, 27, 7, 7),
    ("Mixed veg sabzi", "veg_curry", "main", "vegan", [], 150, 130, 3, 14, 7, 4),
    ("Beans poriyal", "veg_curry", "main", "vegan", ["TN", "KA"], 120, 95, 3, 9, 5, 4),
    ("Palak paneer", "paneer_curry", "main", "veg", [], 150, 260, 12, 9, 19, 3),
    ("Paneer butter masala", "paneer_curry", "main", "veg", [], 150, 330, 11, 12, 26, 2),
    ("Chicken curry", "chicken_dish", "main", "nonveg", [], 200, 300, 28, 8, 17, 1.5),
    ("Grilled chicken", "chicken_dish", "main", "nonveg", [], 150, 240, 36, 2, 9, 0),
    ("Fish curry", "fish_dish", "main", "nonveg", ["KL", "WB"], 150, 210, 22, 6, 11, 1),
    ("Egg bhurji", "egg_dish", "main", "eggetarian", [], 120, 210, 13, 4, 16, 1),
    ("Veg biryani", "biryani", "main", "veg", [], 300, 450, 10, 70, 14, 5),
    ("Chicken biryani", "biryani", "main", "nonveg", ["TG", "KA"], 300, 560, 26, 68, 20, 3),
    ("Bisi bele bath", "biryani", "main", "veg", ["KA"], 250, 380, 11, 58, 11, 7),
    ("Curd rice", "rice_dish", "main", "veg", ["TN", "KA"], 250, 300, 8, 45, 9, 1),
    ("Veg fried rice", "rice_dish", "main", "vegan", [], 250, 380, 8, 60, 12, 3),
    ("Moong dal khichdi", "rice_dish", "main", "veg", [], 250, 300, 11, 48, 7, 5),
    ("Steamed rice", "rice_plain", "carb_base", "vegan", [], 150, 195, 4, 43, 0.4, 0.6),
    ("Brown rice", "rice_plain", "carb_base", "vegan", [], 150, 165, 3.5, 34, 1.3, 2.7),
    ("Chapati", "bread_flat", "carb_base", "vegan", [], 80, 240, 7, 40, 6, 5),
    ("Phulka", "bread_flat", "carb_base", "vegan", [], 60, 160, 5, 30, 2, 4),
    ("Paratha", "bread_flat", "carb_base", "veg", ["PB"], 100, 320, 7, 42, 14, 4),
    ("Whole wheat bread", "bread", "carb_base", "vegan", [], 60, 150, 6, 26, 2, 4),
    ("Idli", "idli", "main", "vegan", ["KA", "TN"], 120, 160, 5, 33, 0.8, 1.5),
    ("Masala dosa", "dosa", "main", "veg", ["KA", "TN"], 180, 390, 8, 55, 15, 4),
    ("Plain dosa", "dosa", "main", "vegan", ["KA", "TN"], 120, 220, 5, 36, 6, 2),
    ("Poha", "breakfast_grain", "main", "vegan", ["MH", "MP"], 200, 270, 5, 47, 7, 3),
    ("Upma", "breakfast_grain", "main", "veg", ["KA", "TN"], 200, 250, 6, 38, 8, 3),
    ("Oats porridge", "breakfast_grain", "main", "veg", [], 250, 220, 8, 35, 5, 5),
    ("Hakka noodles", "noodles", "main", "vegan", [], 250, 430, 9, 62, 16, 3),
    ("Veg ramen", "noodles", "main", "vegan", [], 400, 450, 13, 64, 15, 4),
    ("Soba noodles", "noodles", "main", "vegan", [], 250, 300, 12, 60, 2, 4),
    ("Penne arrabbiata", "pasta", "main", "vegan", [], 250, 380, 12, 66, 8, 5),
    ("Margherita pizza", "pizza", "main", "veg", [], 250, 640, 26, 80, 22, 4),
    ("Veg sandwich", "sandwich", "main", "veg", [], 180, 330, 10, 45, 12, 5),
    ("Kachumber salad", "salad", "side", "vegan", [], 100, 35, 1.5, 7, 0.3, 2),
    ("Sprouts salad", "salad", "side", "vegan", ["MH"], 120, 110, 8, 18, 1, 5),
    ("Raita", "salad", "side", "veg", [], 100, 70, 3.5, 6, 3.5, 0.5),
    ("Veg clear soup", "soup", "side", "vegan", [], 250, 70, 3, 12, 1, 3),
    ("Curd", "yogurt", "accompaniment", "veg", [], 100, 60, 3.5, 4.5, 3.3, 0),
    ("Masala chai", "beverage_hot", "beverage", "veg", [], 150, 90, 3, 12, 3, 0),
    ("Filter coffee", "beverage_hot", "beverage", "veg", ["KA", "TN"], 150, 100, 3, 12, 4, 0),
    ("Buttermilk", "beverage_cold", "beverage", "veg", [], 200, 45, 2.5, 4, 2, 0),
    ("Samosa", "fried_snack", "snack", "veg", [], 70, 260, 4, 26, 16, 2),
    ("Banana", "fruit", "snack", "vegan", [], 120, 105, 1.3, 27, 0.4, 3),
    ("Roasted makhana", "nuts", "snack", "vegan", [], 30, 110, 3.5, 20, 1.5, 2),
    ("Coconut chutney", "condiment", "condiment", "vegan", ["KA", "TN"], 30, 70, 1, 3, 6, 1.5),
    ("Chaat masala", "condiment", "condiment", "vegan", [], 2, 5, 0.2, 0.8, 0.1, 0.2),
    ("Cumin", "spice", "ingredient", "vegan", [], 2, 8, 0.4, 0.9, 0.4, 0.2),
]


def seed_catalog(conn) -> int:
    n = 0
    for i, (name, fam, role, diet, regions, sg, kcal, p, c, f, fib) in enumerate(FOODS, start=1):
        r = conn.execute(
            """insert into public.foods (source, source_code, name, name_norm, family, role, diet, region_states,
                                         serving_g, serving_desc, kcal_serving, protein_serving, carbs_serving,
                                         fat_serving, fibre_serving, attribution)
               values ('demo', %s, %s, lower(%s), %s, %s, %s, %s, %s, '1 serving', %s, %s, %s, %s, %s,
                       'BiteMe demo catalog (synthetic test data)')
               on conflict (source, source_code) do nothing returning id""",
            (f"B4-{i:03d}", name, name, fam, role, diet, regions, sg, kcal, p, c, f, fib)).fetchone()
        n += 1 if r else 0
    return n
