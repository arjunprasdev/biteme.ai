"""B8 test data: the SAME dish in INDB and USDA (different numbers) + a few USDA global mains, so a Bengaluru
and a US-CA user can be told apart by candidates AND by source chips. SYNTHETIC values (source_code 'B8-*')."""
from __future__ import annotations

import psycopg

# name, source, family, role, diet, region_states, serving_g, kcal, protein, carbs, fat, fibre
FOODS = [
    ("Vegetable fried rice", "indb", "rice_dish", "main", "vegan", [], 250, 330, 7, 58, 8, 3),
    ("Vegetable fried rice", "usda", "rice_dish", "main", "vegan", [], 250, 410, 8, 62, 13, 3),
    ("Veggie burger", "usda", "burger", "main", "veg", [], 180, 360, 16, 42, 13, 6),
    ("Pasta primavera", "usda", "pasta", "main", "veg", [], 280, 390, 13, 60, 10, 6),
    ("Grilled cheese sandwich", "usda", "sandwich", "main", "veg", [], 150, 380, 14, 36, 20, 2),
]


def seed_b8(c) -> None:
    for i, (name, src, fam, role, diet, regions, sg, kcal, p, cb, f, fib) in enumerate(FOODS, start=1):
        sid = c.execute("select id from public.nutrient_sources where code = %s",
                        ("indb" if src == "indb" else "usda_fndds",)).fetchone()
        c.execute(
            """insert into public.foods (source, source_code, name, name_norm, family, role, diet, region_states,
                                         serving_g, serving_desc, kcal_serving, protein_serving, carbs_serving,
                                         fat_serving, fibre_serving, source_id, attribution)
               values (%s, %s, %s, lower(%s), %s, %s, %s, %s, %s, '1 serving', %s, %s, %s, %s, %s, %s,
                       'B8 synthetic test row')
               on conflict (source, source_code) do nothing""",
            (src, f"B8-{i:03d}", name, name, fam, role, diet, regions, sg, kcal, p, cb, f, fib,
             sid[0] if sid else None))


def seed_b8_committed(dsn: str) -> None:
    with psycopg.connect(dsn) as c:
        seed_b8(c)
        c.commit()


def unseed_b8(dsn: str) -> None:
    with psycopg.connect(dsn) as c:
        c.execute("delete from public.nutrition_resolutions where food_id in "
                  "(select id from public.foods where source_code like 'B8-%%')")
        c.execute("delete from public.foods where source_code like 'B8-%%'")
        c.commit()
