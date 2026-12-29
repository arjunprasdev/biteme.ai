"""Offline (no DB): classification, portions, compute, rules files."""
import pytest

from app.services.nutrition.classify import classify
from app.services.nutrition.compute import Line, band, choose_source, compute_lines, per_portion, precedence
from app.services.nutrition.portions import parse_portion
from app.services.nutrition.rules import NUTRIENTS, RULE_KEYS, bundled_rules, classification, meal_templates


@pytest.mark.parametrize("name,family,role", [
    ("Chicken Biryani", "biryani", "main"), ("Teriyaki Noodles", "noodles", "main"), ("chaat masala", "condiment", "condiment"),
    ("Cumin seeds", "spice", "ingredient"), ("Dal Tadka", "dal", "main"), ("Butter Naan", "bread_flat", "carb_base"),
    ("Masala Dosa", "dosa", "main"), ("Mango Lassi", "beverage_cold", "beverage"), ("Carrot salad", "salad", "side"),
    ("Gulab Jamun", "dessert", "dessert"), ("Paneer Tikka", "paneer_curry", "main"), ("quantum foam", None, "main")])
def test_classify(name, family, role):
    c = classify(name)
    assert (c.family, c.role) == (family, role)


def test_rules_files_consistent():
    r = bundled_rules()
    fams = {x["family"] for x in classification()["rules"]}
    for key in ("density_bounds", "portion_standards", "macro_priors"):
        assert "_default" in r[key]
        assert {k for k in r[key] if not k.startswith("_")} <= fams, key
    for f, (lo, typ, hi) in ((k, v) for k, v in r["density_bounds"].items() if not k.startswith("_")):
        assert lo <= typ <= hi, f
    for f, sh in ((k, v) for k, v in r["macro_priors"].items() if not k.startswith("_")):
        assert abs(sum(sh) - 1) < 0.02, f
    t = meal_templates()["templates"]
    assert sum(x["cuisine"] == "indian" for x in t) >= 20 and sum(x["cuisine"] == "global" for x in t) >= 10
    for x in t:   # combos: at least one main/carb_base that is not optional
        assert any(s["role"] in ("main", "carb_base") and not s.get("optional") for s in x["slots"]), x["name"]
    assert set(RULE_KEYS) <= set(r)


@pytest.mark.parametrize("text,family,grams,assumed", [
    ("200 g", "dal", 200, False), ("1.5 cups", "dal", 300, True), ("2 rotis", "bread_flat", 80, True),
    ("half plate", "biryani", 150, True), ("bowl of dal", "dal", 150, True), ("", "dal", 150, True),
    ("1/2 kg", None, 500, False), ("2 slices", "pizza", 220, True)])
def test_portions(text, family, grams, assumed):
    p = parse_portion(text, family=family, rules=bundled_rules())
    assert (round(p.grams), p.assumed) == (grams, assumed)


def test_portion_prefers_reference_serving():
    p = parse_portion("2 servings", family="dal", rules=bundled_rules(), serving_g=180, serving_desc="1 katori")
    assert p.grams == 360 and not p.assumed


def test_compute_totals_range_and_coverage():
    a = {"kcal": 350, "protein_g": 22, "carbs_g": 60, "fat_g": 1.5}
    lines = [Line(1, "toor dal", 50, a, "indb", alternatives=[{"kcal": 330, "protein_g": 24}]),
             Line(2, "ghee", 5, {"kcal": 900, "fat_g": 100}, "indb"),
             Line(3, "mystery", 5, None)]
    c = compute_lines(lines)
    assert c.totals["kcal"] == 220.0 and c.totals["protein_g"] == 11.0 and c.totals["fibre_g"] is None
    assert c.lo["kcal"] == 210.0 and c.hi["kcal"] == 220.0      # alternative source widens downward
    assert c.unmapped == ["mystery"] and round(c.coverage, 3) == round(55 / 60, 3)
    point, lo, hi, f = per_portion(c, portion_g=110, servings=1, cooked_weight_g=220, yield_factor=1)
    assert f == 0.5 and point["kcal"] == 110.0


def test_mapping_doubt_widens_band():
    c = compute_lines([Line(1, "x", 100, {"kcal": 100}, "indb", mapping_confidence=0.8)])
    assert (c.lo["kcal"], c.hi["kcal"]) == (80.0, 120.0)


def test_precedence_matches_architecture():
    rows = [{"source_code": "indb_uk_fct", "per_100g": {"kcal": 1}}, {"source_code": "usda_sr_legacy", "per_100g": {"kcal": 2}},
            {"source_code": "indb", "per_100g": {"kcal": 3}}, {"source_code": "usda_foundation", "per_100g": {"kcal": 4}}]
    chosen, alts = choose_source(rows)
    assert chosen["source_code"] == "indb" and [a["source_code"] for a in alts] == ["usda_foundation", "usda_sr_legacy", "indb_uk_fct"]
    assert precedence("unknown") > precedence("usda_branded")


def test_band():
    lo, hi = band({"kcal": 100.0, "fat_g": None}, 0.1)
    assert lo == {"kcal": 90.0, "fat_g": None} and hi["kcal"] == 110.0


def test_nutrient_keys_match_contract():
    from app.domain.contracts import Nutrients
    assert set(NUTRIENTS) == set(Nutrients.model_fields)
