from __future__ import annotations

from openpyxl import Workbook

from scripts.ingest_indb import build_rows


def workbook(path, headers, rows):
    book = Workbook()
    sheet = book.active
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    book.save(path)


def test_importer_maps_actual_indb_workbooks(tmp_path):
    workbook(
        tmp_path / "INDB.xlsx",
        ["food_code", "food_name", "primarysource", "energy_kj", "energy_kcal", "carb_g", "protein_g", "fat_g",
         "freesugar_g", "fibre_g", "sfa_mg", "sodium_mg", "servings_unit", "unit_serving_energy_kcal",
         "unit_serving_protein_g", "unit_serving_freesugar_g", "unit_serving_fibre_g", "unit_serving_sodium_mg",
         "unit_serving_sfa_mg"],
        [["ASC001", "Spinach dal (Palak dal)", "asc_manual", 210, 50, 8, 4, 1, 1, 3, 400, 220, "bowl", 120, 6, 2, 5, 500, 1200]],
    )
    workbook(
        tmp_path / "recipes.xlsx",
        ["recipe_code", "ingredient_name_org", "amount", "unit", "food_code", "food_name"],
        [["ASC001", "Spinach", 100, "g", "V001", "Spinach, raw"],
         ["ASC001", "Oil", 1, "tbsp", "L001", "Oil, vegetable"]],
    )
    workbook(
        tmp_path / "recipes_names.xlsx",
        ["recipe_code", "recipe_name_org", "recipe_name"],
        [["ASC001", "Palak dal", "Spinach dal (Palak dal)"]],
    )
    workbook(
        tmp_path / "recipes_servingsize.xlsx",
        ["recipe_code", "size_of_servings", "servings_unit", "no_of_servings"],
        [["ASC001", 1, "bowl", 2]],
    )
    workbook(
        tmp_path / "recipe_links.xlsx",
        ["Food Names", "Food Code", "Link"],
        [["Spinach dal", "ASC001", "https://example.org/recipe"]],
    )

    row = build_rows(str(tmp_path), {})[0]
    assert row["code"] == "ASC001"
    assert row["dataset_source"] == "asc_manual"
    assert row["source_url"] == "https://example.org/recipe"
    assert "palak dal" in row["aliases"]
    assert row["serving_desc"] == "1 bowl"
    assert row["serving_g"] == 57.5
    assert row["kcal_100"] == 50
    assert row["kcal_serving"] == 120
    assert row["sfa_100"] == 0.4
    assert row["sfa_serving"] == 1.2
    assert row["nutrients_per_100g"].obj["energy_kj"] == 210
    assert row["nutrients_per_serving"].obj["energy_kcal"] == 120
    assert row["ingredients"][0]["ingredient"] == "Spinach, raw"
    assert row["ingredients"][0]["source_food_code"] == "V001"
    assert row["ingredients"][1]["grams"] == 15
