"""Recommendation v3 + verifier (DB, one rolled-back transaction per test) and the 60-prompt golden suite."""
import uuid

import pytest
from psycopg.types.json import Jsonb

from app.domain.contracts import Nutrition, SourceRef
from app.services.nutrition.rules import load_rules
from app.services.reco import service
from app.services.reco.context import RecoContext
from app.services.reco.engine import Candidate, Combo
from app.services.reco.verifier import verify


@pytest.fixture
def seeded(conn):
    from evals.catalog_fixture import seed_catalog
    from scripts.seed_rules import seed
    seed(conn)
    seed_catalog(conn)
    return conn


def mk_user(conn, diet="veg", allergies=(), state="KA", country="IN", gps=None, eaten_kcal=0):
    uid = uuid.uuid4()
    conn.execute("insert into auth.users (id) values (%s)", (uid,))
    conn.execute("""insert into public.profiles (user_id, diet_pref, allergies, region_state, home_country)
                    values (%s, %s, %s, %s, %s)""", (uid, diet, list(allergies), state, country))
    conn.execute("insert into public.goals (user_id, type, targets) values (%s, 'lose_weight', %s)",
                 (uid, Jsonb({"kcal": 1900, "protein_g": 80})))
    if gps:
        conn.execute("insert into public.user_locations (user_id, region_key, source) values (%s, %s, 'gps')",
                     (uid, gps))
    return uid


TIER = {"best": 0, "better": 1, "good": 2}


def test_acceptance_teriyaki_anchor_then_variants_then_others(seeded):
    uid = mk_user(seeded)
    out = service.run(seeded, uid, context="home", anchor="teriyaki noodles", slot="dinner")
    items = out["card"]["items"]
    assert items[0]["is_anchor"] and items[0]["title"].lower().startswith("teriyaki noodles")
    assert len(items[0]["components"]) >= 2                           # a combo, not a lone dish
    noodle_flags = ["noodle" in i["title"].lower() or "ramen" in i["title"].lower() for i in items[1:]]
    assert noodle_flags[0] and noodle_flags == sorted(noodle_flags, reverse=True)   # variants, then others
    assert any(not f for f in noodle_flags)                            # …then other options
    assert out["card"]["headline"].lower().startswith("teriyaki noodles first")


def test_acceptance_dinner_best_better_good_combos_only(seeded):
    uid = mk_user(seeded)
    out = service.run(seeded, uid, context="home", slot="dinner")
    items = out["card"]["items"]
    assert items and [TIER[i["tier"]] for i in items] == sorted(TIER[i["tier"]] for i in items)
    for i in items:
        roles = {c["role"] for c in i["components"]}
        assert roles & {"main", "carb_base"}, i["title"]
        assert not roles <= {"ingredient", "condiment", "spice", "accompaniment", "beverage", "side"}
        assert i["nutrition"]["provenance"] and i["nutrition"]["sources"]


def test_lone_ingredient_request_falls_back_to_meals(seeded):
    uid = mk_user(seeded)
    out = service.run(seeded, uid, context="home", anchor="cumin", slot="lunch")
    assert all(i["title"].lower() != "cumin" for i in out["card"]["items"])
    assert all(not i["is_anchor"] for i in out["card"]["items"])


def test_excluded_anchor_offers_same_family_variants_first(seeded):
    uid = mk_user(seeded, diet="veg")
    out = service.run(seeded, uid, context="home", anchor="chicken biryani", slot="lunch")
    items = out["card"]["items"]
    assert out["anchor_status"] == "excluded"
    assert not any("chicken" in c["name"].lower() for i in items for c in i["components"])
    assert "biryani" in items[0]["title"].lower() or "bisi bele" in items[0]["title"].lower()
    assert any("chicken biryani" in (e.get("name") or "").lower() for e in out["card"]["excluded"]) or \
        any("chicken biryani" in d.lower() for d in out["card"]["disclaimers"])


def test_coffee_anchor_is_paired(seeded):
    uid = mk_user(seeded)
    items = service.run(seeded, uid, context="home", anchor="filter coffee", slot="snack")["card"]["items"]
    assert items[0]["is_anchor"] and len(items[0]["components"]) >= 2


@pytest.mark.parametrize("allergy,banned", [("gluten", ["noodle", "ramen", "chapati", "phulka", "pizza", "penne",
                                                        "sandwich", "bread"]),
                                            ("dairy", ["paneer", "curd", "raita"])])
def test_allergen_hard_filter(seeded, allergy, banned):
    uid = mk_user(seeded, diet="veg", allergies=[allergy])
    for slot in ("breakfast", "lunch", "dinner"):
        for i in service.run(seeded, uid, context="home", slot=slot)["card"]["items"]:
            for c in i["components"]:
                assert not any(b in c["name"].lower() for b in banned), (allergy, c["name"])


def test_location_gps_beats_profile_and_priors_apply(seeded):
    ka = mk_user(seeded, diet="veg", state="KA")
    top = service.run(seeded, ka, context="home", slot="breakfast")["card"]["items"][:3]
    ids = [c["food_id"] for i in top for c in i["components"] if c["food_id"]]
    states = [r["region_states"] for r in seeded.execute("select region_states from public.foods where id = any(%s)",
                                                         (ids,)).fetchall()]
    assert any("KA" in (s or []) for s in states)
    kl = mk_user(seeded, diet="nonveg", state="KA", gps="IN-KL-Kochi")
    out = service.run(seeded, kl, context="home", slot="lunch")
    assert out["context"]["region_key"] == "IN-KL-Kochi"
    assert any("fish curry" in i["title"].lower() for i in out["card"]["items"][:3])


def test_persisted_session_and_items(seeded):
    uid = mk_user(seeded)
    out = service.run(seeded, uid, context="home", slot="dinner")
    sid = out["card"]["session_id"]
    rows = seeded.execute("select rank, is_anchor, components, sources from public.reco_items where session_id = %s "
                          "order by rank", (sid,)).fetchall()
    assert len(rows) == len(out["card"]["items"]) and all(r["components"] and r["sources"] for r in rows)
    env = seeded.execute("select envelope from public.reco_sessions where id = %s", (sid,)).fetchone()["envelope"]
    assert env["items"][0]["title"] == out["card"]["items"][0]["title"]


def test_menu_ranker_v3_ranks_reviewed_items_with_anchor(seeded):
    uid = mk_user(seeded, diet="veg")
    def nut(k):
        return {"kcal": k, "protein_g": 10, "carbs_g": 40, "fat_g": 10, "provenance": "declared", "confidence": 0.9,
                "sources": [{"title": "Menu"}]}
    items = [{"name": "Masala dosa", "nutrition": nut(390), "page_no": 1}, {"name": "Sambar", "nutrition": nut(120), "page_no": 1},
             {"name": "Chicken 65", "nutrition": nut(450), "page_no": 1, "veg_flag": "nonveg"},
             {"name": "Idli", "nutrition": nut(160), "page_no": 1}, {"name": "Filter coffee", "nutrition": nut(100), "page_no": 1}]
    out = service.menu_ranker({})(seeded, uid, items, {"slot": "breakfast", "anchor": "idli"})
    card = out["card"]
    assert out["ranked"] and card["kind"] == "restaurant" and card["items"][0]["is_anchor"]
    assert not any("chicken" in c["name"].lower() for i in card["items"] for c in i["components"])


# ---------------- verifier units ----------------
def _n(kcal, p=10, c=30, f=10, prov="demo"):
    return Nutrition(kcal=kcal, protein_g=p, carbs_g=c, fat_g=f, provenance=prov, confidence=0.7,
                     sources=[SourceRef(title="demo")])


def _combo(*parts, anchor=False):
    comps = [(role, Candidate(name, fam, role, None, "veg", [], [], _n(k))) for name, fam, role, k in parts]
    c = Combo(comps, None, is_anchor=anchor)
    c.nutrition = _n(sum(p[3] for p in parts), 20, 60, 20)
    c.tier = "best"
    return c


def _ctx():
    return RecoContext(user_id=None, slot="dinner", local_date=None, diet_pref="veg")


def test_verifier_removes_lone_and_reorders_anchor():
    rules = load_rules(None)
    lone = _combo(("Cumin", "spice", "ingredient", 8))
    a = _combo(("Dal", "dal", "main", 300), ("Rice", "rice", "carb_base", 200))
    anc = _combo(("Teriyaki noodles", "noodles", "main", 450), ("Soup", "soup", "side", 60), anchor=True)
    v = verify([lone, a, anc], _ctx(), rules, anchor_requested=True)
    assert [c.title for c in v.kept][0].startswith("Teriyaki") and v.rearranged
    assert any(r["title"] == "Cumin" for r in v.removed)


def test_verifier_diet_recheck_is_independent_of_composer():
    rules = load_rules(None)
    bad = _combo(("Chicken curry", "chicken_dish", "main", 300), ("Rice", "rice", "carb_base", 200))
    v = verify([bad], _ctx(), rules, anchor_requested=False)
    assert not v.kept and v.removed[0]["reason"].startswith("R3")


def test_critic_only_on_flags_never_drops_anchor_and_ignores_numeric_notes():
    rules = load_rules(None)
    anc = _combo(("Teriyaki noodles", "noodles", "main", 450), ("Soup", "soup", "side", 60), anchor=True)
    other = _combo(("Dal", "dal", "main", 300), ("Rice", "rice", "carb_base", 200))
    for c in (anc, other):
        c.nutrition = _n(900, 5, 20, 5)              # Atwater mismatch → R4 soft flag on both
    seen = []

    def critic(items):
        seen.append(items)
        return [{"index": 0, "action": "drop", "note": "Check portion"},
                {"index": 1, "action": "drop", "note": "has 900 kcal"}]
    v = verify([anc, other], _ctx(), rules, anchor_requested=True, critic=critic)
    assert seen and v.critic_used
    assert v.kept[0].is_anchor and "Check portion" in v.kept[0].tweaks        # anchor kept, caution added
    assert all("900" not in t for c in v.kept for t in c.tweaks)
    assert [r["title"] for r in v.removed] == [other.title]
    called = []
    verify([_combo(("Dal", "dal", "main", 300), ("Rice", "rice", "carb_base", 200))], _ctx(), rules,
           anchor_requested=False, critic=lambda x: called.append(x) or [])
    assert not called                                    # no soft flags → no critic call


# ---------------- golden suite ----------------
def test_golden_reco_rules_suite_green(migrated_dsn):
    import psycopg
    from evals.reco_rules import run
    res = run(migrated_dsn, record=True)
    assert res["n"] == 60
    assert res["passed"], res["failures"]
    with psycopg.connect(migrated_dsn) as c:
        row = c.execute("select passed, metrics from public.eval_runs where suite = 'reco_rules' "
                        "order by created_at desc limit 1").fetchone()
        assert row[0] is True and row[1]["n"] == 60
        c.execute("delete from public.eval_runs where suite = 'reco_rules'")
        c.commit()
