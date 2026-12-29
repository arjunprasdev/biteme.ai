"""Golden suite B4 — recommendation RULES (60 prompts: combos, anchor, diet, location) → eval_runs.

    python -m evals.reco_rules --dsn $DB [--no-record] [--verbose]

Each case goes text → router heuristic (same code as the assistant fast path) → recommendation service
(engine + verifier, persist=True) and is checked INDEPENDENTLY of the verifier:
  combo     — every item is a combo with a primary (main/carb_base, or snack in snack slot); no item made only
              of ingredients/condiments/spices; tiers are best → better → good when no dish was named.
  anchor    — the named dish is item #1 (is_anchor) unless diet-excluded; same-family variants come before
              other families.
  diet      — no component violates the user's diet / allergies / avoided foods (constraints.violation +
              word lists); an excluded named dish is reported (anchor_status=excluded).
  location  — city/state priors: a region-matching main appears in the top 3 when one exists; GPS
              (user_locations) beats the profile state.
Runs inside ONE transaction that is rolled back (rules + SYNTHETIC demo catalog seeded in it). The
eval_runs row is written on a separate connection unless --no-record.
Catalog = evals/catalog_fixture.py (synthetic, provenance 'demo') — this suite tests rules, not values.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402
from psycopg.types.json import Jsonb  # noqa: E402

from app.assistant.router import heuristic  # noqa: E402
from app.services.reco import service  # noqa: E402
from app.services.nutrition.classify import classify  # noqa: E402
from app.services.reco.constraints import violation  # noqa: E402
from app.services.reco.scoring import TIER_ORDER  # noqa: E402

SUITE = "reco_rules"
VERSION = "b4.1"
PRIMARY = {"main", "carb_base"}
NOT_ALONE = {"ingredient", "condiment", "spice", "accompaniment", "beverage", "side"}

# user profiles: diet, allergies, avoided, region_state, home_country, gps region_key
USERS = {
    "veg_ka": ("veg", [], [], "KA", "IN", None),
    "nonveg_ka": ("nonveg", [], [], "KA", "IN", None),
    "vegan": ("vegan", [], [], None, "IN", None),
    "egg": ("eggetarian", [], [], None, "IN", None),
    "dairy_allergy": ("veg", ["dairy"], [], None, "IN", None),
    "gluten_allergy": ("vegan", ["gluten"], [], None, "IN", None),
    "avoid_paneer": ("veg", [], ["paneer"], None, "IN", None),
    "nonveg_us": ("nonveg", [], [], "CA", "US", None),
    "nonveg_gps_kl": ("nonveg", [], [], "KA", "IN", "IN-KL-Kochi"),
    "veg_none": ("veg", [], [], None, "IN", None),
}

# (category, user, text, slot-if-the-text-has-none, extra expectations)
CASES: list[tuple[str, str, str, str | None, dict]] = [
    # ---- combos (16) ----
    ("combo", "veg_ka", "what should I eat for dinner", None, {}),
    ("combo", "veg_ka", "what should I eat for lunch", None, {}),
    ("combo", "veg_ka", "what should I cook for breakfast", None, {}),
    ("combo", "veg_ka", "suggest a snack", "snack", {}),
    ("combo", "nonveg_ka", "what should I eat for dinner", None, {}),
    ("combo", "nonveg_ka", "what can I cook for lunch", None, {}),
    ("combo", "vegan", "what should I eat for dinner", None, {}),
    ("combo", "vegan", "what should I have for breakfast", None, {}),
    ("combo", "egg", "what should I eat for lunch", None, {}),
    ("combo", "veg_none", "suggest dinner", None, {}),
    ("combo", "veg_none", "recommend something for lunch", None, {}),
    ("combo", "nonveg_us", "what should I eat for dinner", None, {}),
    ("combo", "veg_none", "I want something light for dinner", None, {}),
    ("combo", "veg_none", "what should I eat tonight", None, {}),
    ("combo", "veg_ka", "I want cumin", "lunch", {"no_lone": "cumin"}),
    ("combo", "veg_ka", "I want chaat masala", "snack", {"no_lone": "chaat masala"}),
    # ---- anchor (20) ----
    ("anchor", "veg_none", "I want teriyaki noodles", "dinner", {"anchor": "teriyaki noodles"}),
    ("anchor", "veg_none", "I want teriyaki noodles for dinner", None, {"anchor": "teriyaki noodles"}),
    ("anchor", "veg_ka", "I want masala dosa for breakfast", None, {"anchor": "masala dosa"}),
    ("anchor", "veg_ka", "I'd like paneer butter masala for dinner", None, {"anchor": "paneer butter masala"}),
    ("anchor", "veg_ka", "I want idli for breakfast", None, {"anchor": "idli"}),
    ("anchor", "veg_ka", "craving hakka noodles for dinner", None, {"anchor": "hakka noodles"}),
    ("anchor", "veg_ka", "I want dal tadka for lunch", None, {"anchor": "dal tadka"}),
    ("anchor", "veg_ka", "I want curd rice for lunch", None, {"anchor": "curd rice"}),
    ("anchor", "veg_ka", "I want bisi bele bath for lunch", None, {"anchor": "bisi bele bath"}),
    ("anchor", "nonveg_ka", "I want chicken biryani for lunch", None, {"anchor": "chicken biryani"}),
    ("anchor", "nonveg_ka", "I want chicken curry for dinner", None, {"anchor": "chicken curry"}),
    ("anchor", "nonveg_ka", "I want fish curry for dinner", None, {"anchor": "fish curry"}),
    ("anchor", "veg_ka", "I want filter coffee", "snack", {"anchor": "filter coffee", "paired": True}),
    ("anchor", "veg_ka", "I want veg ramen for dinner", None, {"anchor": "veg ramen"}),
    ("anchor", "vegan", "I want soba noodles for dinner", None, {"anchor": "soba noodles"}),
    ("anchor", "veg_ka", "I want upma for breakfast", None, {"anchor": "upma"}),
    ("anchor", "veg_ka", "I want plain dosa for breakfast", None, {"anchor": "plain dosa"}),
    ("anchor", "veg_ka", "I want palak paneer for dinner", None, {"anchor": "palak paneer"}),
    ("anchor", "egg", "I want egg bhurji for breakfast", None, {"anchor": "egg bhurji"}),
    ("anchor", "veg_ka", "I want rasam for lunch", None, {"anchor": "rasam"}),
    # ---- diet (14) ----
    ("diet", "veg_ka", "I want chicken biryani for lunch", None, {"excluded_anchor": True}),
    ("diet", "veg_ka", "I want fish curry for dinner", None, {"excluded_anchor": True}),
    ("diet", "vegan", "I want paneer butter masala for dinner", None, {"excluded_anchor": True}),
    ("diet", "vegan", "I want curd rice for lunch", None, {"excluded_anchor": True}),
    ("diet", "vegan", "what should I eat for lunch", None, {}),
    ("diet", "dairy_allergy", "what should I eat for dinner", None, {}),
    ("diet", "dairy_allergy", "I want palak paneer for dinner", None, {"excluded_anchor": True}),
    ("diet", "gluten_allergy", "what should I eat for dinner", None, {}),
    ("diet", "gluten_allergy", "I want hakka noodles for dinner", None, {"excluded_anchor": True}),
    ("diet", "avoid_paneer", "what should I eat for dinner", None, {}),
    ("diet", "avoid_paneer", "I want paneer butter masala for dinner", None, {"excluded_anchor": True}),
    ("diet", "veg_none", "I want egg bhurji for breakfast", None, {"excluded_anchor": True}),
    ("diet", "egg", "I want chicken curry for dinner", None, {"excluded_anchor": True}),
    ("diet", "veg_ka", "what should I eat for lunch", None, {}),
    # ---- location (10) ----
    ("location", "veg_ka", "what should I eat for breakfast", None, {"region": "KA"}),
    ("location", "veg_ka", "what should I eat for lunch", None, {"region": "KA"}),
    ("location", "nonveg_ka", "what should I eat for breakfast", None, {"region": "KA"}),
    # B8: GPS → IP → profile; a profile with only home_country gives the country-level key 'IN' (was None in B4)
    ("location", "vegan", "what should I eat for breakfast", None, {"region_key": "IN"}),
    ("location", "nonveg_us", "what should I eat for lunch", None, {"region_key": "US-CA"}),
    ("location", "nonveg_us", "what should I eat for breakfast", None, {"region_key": "US-CA"}),
    ("location", "nonveg_gps_kl", "what should I eat for dinner", None, {"region": "KL", "region_key": "IN-KL-Kochi"}),
    ("location", "nonveg_gps_kl", "what should I eat for lunch", None, {"region": "KL", "region_key": "IN-KL-Kochi"}),
    ("location", "veg_ka", "what should I eat for dinner", None, {"region": "KA"}),
    ("location", "nonveg_ka", "what should I eat for lunch", None, {"region": "KA"}),
]
assert len(CASES) == 60, len(CASES)

DAIRY = ["paneer", "curd", "raita", "milk", "ghee", "butter", "cheese", "dahi", "coffee"]
WORDS = {"vegan": DAIRY, "dairy_allergy": DAIRY,
         "gluten_allergy": ["noodles", "chapati", "roti", "naan", "upma", "ramen", "soba", "bread", "paratha", "phulka",
                            "penne", "pasta", "pizza", "sandwich", "samosa", "burger"],
         "avoid_paneer": ["paneer"]}
GLUTEN_FAMILIES = {"noodles", "pasta", "pizza", "sandwich", "bread", "bread_flat"}
NONVEG = ["chicken", "fish", "mutton", "prawn", "egg", "keema"]


@dataclass
class Outcome:
    case: tuple
    ok: bool = True
    failures: list[str] = field(default_factory=list)
    ms: float = 0.0
    titles: list[str] = field(default_factory=list)

    def fail(self, why: str):
        self.ok = False
        self.failures.append(why)


def _mk_users(c) -> dict[str, uuid.UUID]:
    ids = {}
    for key, (diet, allergies, avoided, state, country, gps) in USERS.items():
        uid = uuid.uuid4()
        c.execute("insert into auth.users (id) values (%s)", (uid,))
        c.execute("""insert into public.profiles (user_id, diet_pref, allergies, avoided_foods, region_state, home_country)
                     values (%s, %s, %s, %s, %s, %s)""", (uid, diet, allergies, avoided, state, country))
        c.execute("insert into public.goals (user_id, type, targets) values (%s, 'lose_weight', %s)",
                  (uid, Jsonb({"kcal": 1900, "protein_g": 80, "carbs_g": 230, "fat_g": 60})))
        if gps:
            c.execute("""insert into public.user_locations (user_id, region_key, source)
                         values (%s, %s, 'gps')""", (uid, gps))
        ids[key] = uid
    return ids


def _foods(c) -> dict[int, dict]:
    return {r["id"]: r for r in c.execute("select id, name, family, role, region_states from public.foods").fetchall()}


def check(c, uid, profile_key, case, foods) -> Outcome:
    cat, _, text, slot_default, exp = case
    o = Outcome(case)
    r = heuristic(text)
    args = dict(r.args) if r.tool == "recommend_meals" else {}
    if r.tool != "recommend_meals":
        o.fail(f"router: {r.intent} (expected recommend_meals)")
        return o
    slot = args.get("slot") or slot_default
    t0 = time.perf_counter()
    out = service.run(c, uid, context="home", anchor=args.get("anchor"), slot=slot, constraints={})
    o.ms = round((time.perf_counter() - t0) * 1000, 1)
    card = out["card"]
    items = card["items"]
    o.titles = [f"{i['rank']}.{i['tier'][0]}{'*' if i['is_anchor'] else ''} {i['title']}" for i in items]
    if not items:
        o.fail("no items")
        return o
    diet, allergies, avoided, *_ = USERS[profile_key]
    # combo + diet on every item
    for it in items:
        roles = [x["role"] for x in it["components"]]
        if not (set(roles) & PRIMARY or ("snack" in roles and card.get("slot") == "snack")):
            o.fail(f"R1 no primary: {it['title']} {roles}")
        if all(rl in NOT_ALONE for rl in roles):
            o.fail(f"lone non-meal item: {it['title']}")
        for x in it["components"]:
            fam = foods.get(x.get("food_id") or -1, {}).get("family") or classify(x["name"]).family
            why = violation(x["name"], fam, diet_pref=diet, allergies=allergies, avoided=avoided)
            low = x["name"].lower()
            if why:
                o.fail(f"diet: {x['name']} — {why}")
            if diet in ("veg", "vegan") and any(w in low for w in NONVEG):
                o.fail(f"nonveg for {diet}: {x['name']}")
            if diet == "eggetarian" and any(w in low for w in NONVEG if w != "egg"):
                o.fail(f"meat for eggetarian: {x['name']}")
            if profile_key == "gluten_allergy" and fam in GLUTEN_FAMILIES:
                o.fail(f"gluten family {fam}: {x['name']}")
            for w in WORDS.get(profile_key, []):
                if w in low:
                    o.fail(f"{profile_key}: '{w}' in {x['name']}")
        n = it["nutrition"]
        if not n.get("provenance") or not n.get("sources"):
            o.fail(f"R5 provenance/sources missing: {it['title']}")
    # ordering
    anchor = exp.get("anchor")
    if anchor:
        if not items[0]["is_anchor"] or anchor.split()[0] not in items[0]["title"].lower():
            o.fail(f"anchor not first: {items[0]['title']}")
        fam = classify(anchor).family
        fams = [classify(it["components"][0]["name"]).family for it in items[1:]]
        if fam in fams:
            last_same = max(i for i, f in enumerate(fams) if f == fam)
            first_other = min((i for i, f in enumerate(fams) if f != fam), default=len(fams))
            if last_same > first_other:
                o.fail(f"variants not grouped after anchor: {fams}")
        if exp.get("paired") and len(items[0]["components"]) < 2:
            o.fail("non-meal anchor shown alone")
    elif exp.get("excluded_anchor"):
        if out["anchor_status"] != "excluded":
            o.fail(f"anchor_status {out['anchor_status']} (expected excluded)")
        if any(it["is_anchor"] for it in items):
            o.fail("excluded dish shown as anchor")
    else:
        ranks = [TIER_ORDER[it["tier"]] for it in items]
        if ranks != sorted(ranks):
            o.fail(f"tiers not best→better→good: {[it['tier'] for it in items]}")
    no_lone = exp.get("no_lone")
    if no_lone and any(it["title"].lower() == no_lone for it in items):
        o.fail(f"lone ingredient shown: {no_lone}")
    # location
    if "region_key" in exp and out["context"]["region_key"] != exp["region_key"]:
        o.fail(f"region_key {out['context']['region_key']} != {exp['region_key']}")
    if exp.get("region"):
        st = exp["region"]
        exists = any(st in (f["region_states"] or []) for f in foods.values()
                     if f["role"] in PRIMARY and not violation(f["name"], f["family"], diet_pref=diet,
                                                               allergies=allergies, avoided=avoided))
        top = [x for it in items[:3] for x in it["components"]]
        hit = any(st in (foods.get(x.get("food_id") or -1, {}).get("region_states") or []) for x in top)
        if exists and not hit:
            o.fail(f"no {st} item in top 3")
    return o


def run(dsn: str, record: bool = True, verbose: bool = False) -> dict:
    from evals.catalog_fixture import seed_catalog
    from scripts.seed_rules import seed
    t0 = time.perf_counter()
    with psycopg.connect(dsn, row_factory=dict_row) as c:
        seed(c)
        seed_catalog(c)
        ids = _mk_users(c)
        foods = _foods(c)
        outs = [check(c, ids[case[1]], case[1], case, foods) for case in CASES]
        c.rollback()
    by: dict[str, dict] = {}
    for o in outs:
        b = by.setdefault(o.case[0], {"n": 0, "passed": 0})
        b["n"] += 1
        b["passed"] += int(o.ok)
    lat = sorted(o.ms for o in outs)
    metrics = {"n": len(outs), "passed": sum(o.ok for o in outs), "by_category": by,
               "latency_ms_p50": lat[len(lat) // 2], "latency_ms_p95": lat[int(len(lat) * 0.95) - 1],
               "failures": [{"case": o.case[2], "user": o.case[1], "why": o.failures} for o in outs if not o.ok],
               "wall_s": round(time.perf_counter() - t0, 2)}
    passed = metrics["passed"] == metrics["n"]
    if verbose:
        for o in outs:
            print(("PASS " if o.ok else "FAIL ") + f"[{o.case[0]}/{o.case[1]}] {o.case[2]!r} {o.ms}ms")
            print("     " + " | ".join(o.titles[:5]))
            for f in o.failures:
                print("     ✗ " + f)
    if record:
        with psycopg.connect(dsn) as c:
            c.execute("""insert into public.eval_runs (suite, model, prompt_version, agent_version, metrics, passed, notes)
                         values (%s, %s, %s, %s, %s, %s, %s)""",
                      (SUITE, "rules-only (no LLM)", VERSION, "reco_v3", Jsonb(metrics), passed,
                       "synthetic demo catalog; tests rules not nutrient values"))
            c.commit()
    # B9 fix: `metrics["passed"]` (a case COUNT) used to overwrite the boolean, so the CLI exit code / gate was
    # green whenever at least one case passed. The boolean now wins; the count is `passed_cases`.
    return {**metrics, "passed_cases": metrics["passed"], "passed": passed}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    ap.add_argument("--no-record", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    res = run(a.dsn, record=not a.no_record, verbose=a.verbose)
    print(json.dumps({k: v for k, v in res.items() if k != "failures"}, indent=1))
    if res["failures"]:
        print(json.dumps(res["failures"], indent=1, ensure_ascii=False))
    sys.exit(0 if res["passed"] else 1)
