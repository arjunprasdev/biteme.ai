"""B2 against a migrated Postgres: seed rules, INDB graph + FCT, USDA ingest, resolver ladder, evals."""
import pytest

from app.db.repos.food_graph import FoodGraphRepo
from app.services.nutrition.resolver import NutritionResolver, key_hash
from app.services.nutrition.rules import load_rules, rules_version
from scripts import ingest_indb_graph as indb
from scripts import ingest_usda as usda
from scripts.seed_rules import seed
from tests.fixtures.make_fixtures import write_fct, write_fdc


def _indb_food(conn, code, name, *, kcal100=None, serving_g=None, kcal_s=None, prot_s=None, lines=()):
    f = conn.execute(
        """insert into public.foods (source, source_code, name, name_norm, serving_g, serving_desc, kcal_100,
                                     kcal_serving, protein_serving, carbs_serving, fat_serving, attribution)
           values ('indb', %s, %s, lower(%s), %s, '1 katori', %s, %s, %s, %s, %s, 'Indian Nutrient Databank (INDB)')
           returning id""", (code, name, name, serving_g, kcal100, kcal_s, prot_s,
                              None if kcal_s is None else 20, None if kcal_s is None else 6)).fetchone()["id"]
    for ing, g, sc in lines:
        conn.execute("""insert into public.food_ingredients (food_id, ingredient, ingredient_norm, grams, source_food_code)
                        values (%s, %s, lower(%s), %s, %s)""", (f, ing, ing, g, sc))
    return f


@pytest.fixture
def world(conn, tmp_path):
    seed(conn)
    dal = _indb_food(conn, "ASC001", "Dal tadka", kcal100=110, serving_g=150, kcal_s=165, prot_s=7.5,
                     lines=[("Toor dal", 50, "A013"), ("Ghee", 5, "T001"), ("Onion", 30, "D088")])
    khichdi = _indb_food(conn, "ASC002", "Moong dal khichdi", serving_g=250,       # no published values
                         lines=[("Rice raw", 60, "A015"), ("Moong dal", 40, "B011"), ("Ghee", 5, "T001")])
    fct = write_fct(tmp_path / "US_fct.xlsx", [
        ("A013", "Toor dal", 343, 22.3, 57.6, 1.7, 9, 0.5, 17, 400), ("T001", "Ghee", 900, 0, 0, 100, 0, 0, 2, 60000),
        ("D088", "Onion", 40, 1.1, 9.3, 0.1, 1.7, 4.2, 4, 40), ("A015", "Rice raw", 356, 7.9, 78, 0.5, 2.8, 0.1, 5, 150),
        ("B011", "Moong dal", 348, 24, 59, 1.2, 8.2, 2, 15, 300)])
    stats = {"classified": indb.step_classify(conn, False), "graph": indb.step_graph(conn),
             "fct": indb.step_fct(conn, [(fct, "indb_us_fct")], {})}
    d = write_fdc(tmp_path / "fdc")
    ing = usda.ingest_ingredients(conn, [d])
    stats["usda"] = {"ingredients": len(ing), "fndds": usda.ingest_fndds(conn, [d], ing),
                     "branded": usda.ingest_branded(conn, [d])}
    return {"dal": dal, "khichdi": khichdi, "stats": stats, "fdc": d}


def test_seed_rules_idempotent_and_active(conn):
    seed(conn); seed(conn)
    r = load_rules(conn)
    assert r["_versions"]["density_bounds"] == 1 and "dal" in r["density_bounds"]
    assert conn.execute("select count(*) n from public.meal_templates").fetchone()["n"] == 36
    assert "density_bounds:1" in rules_version(r)


def test_indb_graph_and_fct(world, conn):
    s = world["stats"]
    assert s["graph"]["recipes_new_or_changed"] == 2 and s["fct"]["US_fct.xlsx"]["linked_ingredients"] == 5
    assert s["fct"]["ingredients_without_composition"] == 0
    f = conn.execute("select role, family, cuisine, source_id from public.foods where id = %s", (world["dal"],)).fetchone()
    assert (f["role"], f["family"], f["cuisine"]) == ("main", "dal", "indian") and f["source_id"]
    # rerun: no new recipe versions, sfa_mg converted to g
    assert indb.step_graph(conn)["recipes_unchanged"] == 2
    ghee = conn.execute("""select n.per_100g from public.ingredient_nutrients n join public.ingredients i on i.id = n.ingredient_id
                           where i.name_norm = 'ghee'""").fetchone()["per_100g"]
    assert ghee["sfa_g"] == 60.0


def test_fct_missing_columns_fail_loudly(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook(); wb.active.append(["Code", "Calories"]); p = tmp_path / "x.xlsx"; wb.save(p)
    with pytest.raises(SystemExit, match="required columns"):
        indb.read_sheet(p, {})
    assert indb.read_sheet(p, {"code": "Code", "kcal": "Calories"}) == {}


def test_usda_ingest(world, conn):
    u = world["stats"]["usda"]
    assert u["ingredients"] == 4 and u["fndds"]["foods"] == 2 and u["fndds"]["recipes"] == 2 and u["branded"] == 1
    rice = conn.execute("""select n.per_100g from public.ingredient_nutrients n join public.ingredients i on i.id=n.ingredient_id
                           where i.name_norm = 'rice white raw'""").fetchone()["per_100g"]
    assert rice["kcal"] == 360                                          # Atwater fallback 2047
    t = conn.execute("select * from public.foods where source='usda' and source_code='2001'").fetchone()
    assert float(t["serving_g"]) == 220 and float(t["kcal_serving"]) == 363.0 and t["family"] == "noodles"
    assert usda.ingest_branded(conn, [world["fdc"]]) == 1               # idempotent on barcode
    assert conn.execute("select count(*) n from public.products").fetchone()["n"] == 1


def test_resolver_indb_published(world, conn):
    r = NutritionResolver(conn).resolve("dal tadka", region_key="IN-KA-Bengaluru")
    n = r.nutrition
    assert r.rung == "indb" and n.provenance == "indb" and n.kcal == 165 and n.status == "final"
    assert n.sources and n.sources[0].title == "Indian Nutrient Databank" and n.range["kcal"][0] < 165 < n.range["kcal"][1]
    g = NutritionResolver(conn).resolve("dal tadka", portion="300 g")
    assert g.nutrition.kcal == 330                                      # 110 kcal/100 g × 300 g


def test_resolver_cache_and_key(world, conn):
    rv = NutritionResolver(conn)
    a = rv.resolve("Dal Tadka", region_key="IN-KA-Bengaluru")
    b = rv.resolve("dal  tadka!", region_key="in-ka-bengaluru")
    assert b.from_cache and b.resolution_id == a.resolution_id and b.nutrition.kcal == a.nutrition.kcal
    assert key_hash("dal", None, None, "IN", rv.rv) != key_hash("dal", None, None, "US", rv.rv)


def test_resolver_recipe_compute_when_no_published(world, conn):
    r = NutritionResolver(conn).resolve("moong dal khichdi", portion="250 g", use_cache=False)
    n = r.nutrition
    # raw 105 g: 60×3.56 + 40×3.48 + 5×9 = 213.6+139.2+45 = 397.8 kcal; yield 1.0 → 250 g = 397.8×250/105
    assert r.rung == "recipe" and n.provenance == "indb" and abs(n.kcal - 947.14) < 0.1
    assert {s.title for s in n.sources} >= {"Indian Nutrient Databank", "INDB US food composition sheet"}


def test_resolver_usda_dish_and_anchor_not_borrowed(world, conn):
    rv = NutritionResolver(conn)
    t = rv.resolve("teriyaki noodles with chicken", use_cache=False)
    assert t.rung == "usda" and t.nutrition.provenance == "usda" and t.nutrition.kcal == 363.0
    # a different noodle dish must NOT borrow teriyaki numbers (score < 0.84) → labelled estimate
    h = rv.resolve("hakka noodles", use_cache=False)
    assert h.rung == "estimate" and h.nutrition.status == "provisional" and h.nutrition.sources == []
    assert h.nutrition.kcal == 540.0 and h.nutrition.range["kcal"] == (360.0, 900.0)   # noodles 180 kcal/100 g × 300 g


def test_resolver_declared_scales_macros(world, conn):
    r = NutritionResolver(conn).resolve("dal tadka", declared={"kcal": 330, "source": {"title": "Menu: Cafe X"}})
    n = r.nutrition
    assert n.provenance == "declared" and n.kcal == 330 and n.protein_g == 15.0          # 7.5 × 2
    assert n.sources[0].title == "Menu: Cafe X" and any(c.get("scaled_from_reference") for c in r.chain)


def test_resolver_product_region(world, conn):
    r = NutritionResolver(conn).resolve("third wave style cold coffee", region_key="US-CA", use_cache=False)
    assert r.rung == "product" and r.nutrition.provenance == "usda" and r.nutrition.kcal == 175.0   # 70 × 250 ml
    assert r.nutrition.sources[0].title.startswith("FoodData Central")


def test_semantic_family_only_changes_estimate_prior(world, conn):
    repo = FoodGraphRepo(conn)
    dal = world["dal"]
    v = [1.0] + [0.0] * 767
    repo.upsert_embedding("food", dal, "Dal tadka | dal", v)

    class E:
        def embed_query(self, text): return v
    r = NutritionResolver(conn, embedder=E()).resolve("arhar special", use_cache=False, persist=False)
    assert r.rung == "estimate" and any(c.get("rung") == "semantic_family" and c["family"] == "dal" for c in r.chain)
    assert r.nutrition.kcal == 165.0                                    # dal prior 110 × 150 g, NOT dal tadka's values


def test_evals_run(world, conn):
    from evals.nutrition_accuracy import evaluate
    from evals.resolve_coverage import run
    out = run(conn, ["dal tadka", "moong dal khichdi", "teriyaki noodles with chicken", "unicorn stew"], target=0.75)
    assert out["resolved_without_estimate"] == 3 and out["passed"] and out["unsourced_non_estimates"] == []
    acc = evaluate(conn, n_indb=1, n_fndds=1)
    assert acc["indb"]["eligible"] == 1 and acc["indb"]["kcal100_mape"] is not None
    assert conn.execute("select count(*) n from public.eval_runs").fetchone()["n"] == 2
