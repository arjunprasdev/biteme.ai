"""Tiny synthetic fixtures shaped like the real exports (FDC CSV headers; INDB-style FCT workbook).
Values are illustrative, NOT real composition data."""
from __future__ import annotations

import csv
from pathlib import Path

HERE = Path(__file__).parent


def write_fdc(d: Path = HERE / "fdc") -> Path:
    d.mkdir(parents=True, exist_ok=True)
    foods = [
        ("1001", "foundation_food", "Rice, white, raw", "20"),
        ("1002", "sr_legacy_food", "Soy sauce", "16"),
        ("1003", "sr_legacy_food", "Noodles, egg, dry", "20"),
        ("1004", "foundation_food", "Chicken breast, raw", "5"),
        ("2001", "survey_fndds_food", "Teriyaki noodles with chicken", "58"),
        ("2002", "survey_fndds_food", "Spaghetti with tomato sauce", "58"),
        ("3001", "branded_food", "THIRD WAVE STYLE COLD COFFEE", "14"),
        ("3002", "branded_food", "NO BARCODE BAR", "25"),
    ]
    with (d / "food.csv").open("w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["fdc_id", "data_type", "description", "food_category_id", "publication_date"])
        for f in foods: w.writerow([*f, "2024-04-01"])
    N = {  # fdc_id: {nutrient_id: amount per 100 g}
        "1001": {2047: 360, 1003: 6.6, 1005: 79, 1004: 0.6, 1079: 1.3, 1093: 5},          # energy only as 2047
        "1002": {1008: 53, 1003: 8, 1005: 4.9, 1004: 0.6, 1093: 5490, 2000: 0.4},
        "1003": {1008: 384, 1003: 14, 1005: 71, 1004: 4.4, 1079: 3.3, 1093: 21, 1258: 1.0},
        "1004": {1008: 120, 1003: 22.5, 1005: 0, 1004: 2.6, 1093: 45, 1258: 0.6},
        "2001": {1008: 165, 1003: 9.5, 1005: 22, 1004: 4.2, 1079: 1.2, 2000: 4.0, 1093: 480, 1258: 0.9},
        "2002": {1008: 130, 1003: 4.5, 1005: 23, 1004: 2.0, 1079: 1.8, 2000: 3.1, 1093: 300, 1258: 0.4},
        "3001": {1008: 70, 1003: 2.5, 1005: 11, 1004: 1.8, 2000: 10, 1093: 50},
        "3002": {1008: 400, 1003: 10, 1005: 60, 1004: 14},
    }
    with (d / "food_nutrient.csv").open("w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["id", "fdc_id", "nutrient_id", "amount", "data_points"])
        i = 1
        for fid, m in N.items():
            for nid, amt in m.items():
                w.writerow([i, fid, nid, amt, ""]); i += 1
    with (d / "food_portion.csv").open("w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["id", "fdc_id", "seq_num", "amount", "measure_unit_id", "portion_description", "modifier", "gram_weight"])
        w.writerow([1, "2001", 1, 1, 9999, "1 cup", "", 220]); w.writerow([2, "2001", 2, 1, 9999, "1 plate", "", 400])
        w.writerow([3, "2002", 1, 1, 9999, "1 cup", "", 250])
    with (d / "input_food.csv").open("w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["id", "fdc_id", "fdc_id_of_input_food", "seq_num", "amount", "sr_code", "sr_description", "unit", "portion_code", "portion_description", "gram_weight"])
        w.writerow([1, "2001", "1003", 1, 1, "", "Noodles, egg, dry", "", "", "", 60])
        w.writerow([2, "2001", "1004", 2, 1, "", "Chicken breast, raw", "", "", "", 70])
        w.writerow([3, "2001", "1002", 3, 1, "", "Soy sauce", "", "", "", 15])
        w.writerow([4, "2002", "", 1, 1, "", "Pasta, dry", "", "", "", 80])
    with (d / "branded_food.csv").open("w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["fdc_id", "brand_owner", "brand_name", "gtin_upc", "serving_size", "serving_size_unit", "household_serving_fulltext", "branded_food_category"])
        w.writerow(["3001", "Example Beverages", "Example Brew", "000111222333", 250, "ml", "1 bottle", "Coffee"])
        w.writerow(["3002", "Example Snacks", "Example", "", 40, "g", "1 bar", "Bars"])
    return d


def write_fct(path: Path, rows: list[tuple]) -> Path:
    import openpyxl
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "US_fct"
    ws.append(["food_code", "food_name", "energy_kcal", "protein_g", "carb_g", "fat_g", "fibre_g", "freesugar_g", "sodium_mg", "sfa_mg"])
    for r in rows: ws.append(list(r))
    wb.save(path)
    return path
