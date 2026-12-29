"""B8 offline: fact parsing, places, region priors, chips, meal context rules, preference maths, IP provider."""
from __future__ import annotations

from datetime import date, datetime

import httpx
import pytest

from app.domain.contracts import Nutrition, SourceRef
from app.services.personal import context_prefs, meal_context, places
from app.services.personal.location import IpinfoGeo, public_ip
from app.services.personal.memory import parse_fact
from app.services.personal.region import dish_fit, preferred_datasets, shared_place, source_chip, template_fit


@pytest.mark.parametrize("text,keys", [
    ("I don't eat mushrooms", ["dislike:mushroom"]),
    ("I'm allergic to peanuts and cashews", ["allergy:peanut", "allergy:cashew"]),
    ("I have a gluten allergy", ["allergy:gluten"]),
    ("I'm vegan", ["diet:pref"]),
    ("I don't eat meat", ["diet:pref"]),
    ("I love dosa.", ["like:dosa"]),
    ("I eat dinner late", ["routine:dinner"]),
    ("No onion please", ["dislike:onion"]),
    ("Remember that I avoid brinjal", ["dislike:brinjal"]),
])
def test_parse_fact(text, keys):
    assert [f.fact_key for f in parse_fact(text)] == keys


def test_parse_fact_values_and_notes():
    f = parse_fact("I don't eat mushrooms")[0]
    assert f.value["words"] == ["mushroom", "mushrooms"] and f.text == "I don't eat mushrooms"
    assert parse_fact("I'm vegan")[0].value == {"diet": "vegan"}
    assert parse_fact("I don't eat meat")[0].value == {"diet": "veg"}
    n = parse_fact("my sister visits on Sundays")
    assert n[0].fact_key.startswith("note:") and parse_fact("my sister visits on Sundays")[0].fact_key == n[0].fact_key


def test_places():
    r = places.parse("IN-KA-Bengaluru")
    assert r.levels() == ["IN-KA-Bengaluru", "IN-KA", "IN"] and places.label("IN-KA") == "Karnataka"
    assert places.label("US-CA") == "California" and places.label("IN") == "India"
    assert places.parse("US-CA-San Jose").city == "San Jose"
    assert places.nearest_city(12.9716, 77.5946)["city"] == "Bengaluru"
    assert places.nearest_city(37.3382, -121.8863)["city"] == "San Jose"
    assert places.nearest_city(-45.0, 170.0) is None
    assert places.state_code("IN", "Karnataka") == "KA" and places.find_city("bangalore")["city"] == "Bengaluru"


def test_region_priors():
    blr, sj = places.parse("IN-KA-Bengaluru"), places.parse("US-CA-San Jose")
    assert dish_fit(blr, region_states=["KA", "TN"], family="dal") == 1.0
    assert dish_fit(blr, family="dal") == 0.5 and dish_fit(sj, family="dal") == 0.0
    assert dish_fit(sj, family="pasta") == 0.5 and dish_fit(sj, source="usda", family="rice_dish") == 0.5
    assert dish_fit(blr, source="usda", family="pasta") == 0.0
    assert template_fit(blr, {"cuisine": "indian", "region_states": ["KA"]}) == 1.0
    assert template_fit(sj, {"cuisine": "global"}) == 0.5 and template_fit(None, {"cuisine": "global"}) == 0.0
    assert preferred_datasets("US-CA") == ["usda", "indb"] and preferred_datasets("IN-KA") == ["indb", "usda"]
    assert preferred_datasets(None) == ["indb", "usda"]


def test_shared_place_and_chip_without_db():
    assert shared_place("IN", "IN-KA-Bengaluru") == "India"
    assert shared_place("IN-KA-Bengaluru", "IN-KA-Bengaluru") == "Bengaluru"
    assert shared_place("IN-KA", "IN-KA-Bengaluru") == "Karnataka"
    assert shared_place("US", "IN-KA-Bengaluru") is None and shared_place("IN-TN", "IN-KA") == "India"
    n = Nutrition(kcal=100, provenance="demo", confidence=0.5, sources=[SourceRef(title="Demo")])
    chip = source_chip(None, n, "IN-KA")
    assert chip["label"] == "Demo" and chip["place"] is None


def test_meal_context_rules():
    assert [meal_context.daypart(h) for h in (5, 8, 12, 16, 19, 23, 2)] == [
        "early_morning", "morning", "midday", "afternoon", "evening", "late_night", "late_night"]
    assert meal_context.season("IN-KA-Bengaluru", date(2026, 7, 1)) == "monsoon"
    assert meal_context.season("IN-TN-Chennai", date(2026, 11, 1)) == "monsoon"        # north-east monsoon
    assert meal_context.season("IN-KA", date(2026, 11, 1)) == "post_monsoon"
    assert meal_context.season("US-CA", date(2026, 4, 1)) is None                       # no mapping → no guess
    assert meal_context.season("US-CA", date(2026, 12, 25)) == "winter"
    assert meal_context.day_type("IN", date(2026, 12, 26)) == "weekend"
    assert meal_context.day_type("IN", date(2026, 12, 28)) == "weekday"
    assert meal_context.is_travel(places.parse("US-CA"), places.parse("IN-KA"))
    assert meal_context.is_travel(places.parse("IN-TN-Chennai"), places.parse("IN-KA"))
    assert not meal_context.is_travel(places.parse("IN-KA-Bengaluru"), places.parse("IN-KA"))
    assert not meal_context.is_travel(places.parse("IN-TN"), places.parse("IN"))          # unknown home state


def _meal(i, d, families, **ctx):
    return {"id": f"m{i}", "local_date": d, "families": set(families), "foods": set(), **ctx}


def test_preference_shrinkage_min_support_and_seasons():
    meals = []
    # 4 weeks: evening dal on 4 weekday evenings (2 weeks apart), plus other meals
    for i, d in enumerate([date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 10), date(2026, 11, 11)]):
        meals.append(_meal(i, d, ["dal"], daypart="evening", day_type="weekday", season="post_monsoon"))
    for i, d in enumerate([date(2026, 11, 4), date(2026, 11, 12), date(2026, 11, 13), date(2026, 11, 14)], start=10):
        meals.append(_meal(i, d, ["idli"], daypart="morning", day_type="weekday", season="post_monsoon"))
    meals.append(_meal(20, date(2026, 11, 15), ["dal"], daypart="morning", day_type="weekend", season="post_monsoon"))
    rows = context_prefs.compute(meals, k=5, min_count=3)
    by = {(r["context_key"], r["subject"]): r for r in rows}
    p = 5 / 9
    ev = by[("daypart=evening", "dal")]
    assert ev["count"] == 4 and ev["smoothed_score"] == round((4 + 5 * p) / (4 + 5), 4)   # shrunk toward global
    assert ev["smoothed_score"] < 1.0 and ev["lift"] > 1.3
    assert by[("all", "dal")]["smoothed_score"] == round(p, 4)
    assert not any(k[0].startswith("season=") for k in by)                                  # one season only
    assert ("day_type=weekend", "dal") not in by                                            # 1 meal < min support
    # min support across weeks: 3 meals in ONE week is not a pattern
    one_week = [_meal(i, date(2026, 11, 2 + i), ["poha"], daypart="morning") for i in range(3)]
    assert not [r for r in context_prefs.compute(one_week, k=5, min_count=3) if r["context_key"] != "all"]


def test_context_fit_uses_lift_skips_rejected_and_uses_likes():
    from app.services.reco.engine import Candidate, Combo
    fit = context_prefs.ContextFit.__new__(context_prefs.ContextFit)
    fit.keys, fit.likes = ["daypart=evening"], [{"item": "dosa", "words": ["dosa"], "text": "I love dosa"}]
    fit.glob = {("family", "dal"): 0.4}
    fit.stats = [{"context_key": "daypart=evening", "subject_type": "family", "subject": "dal", "count": 5,
                  "smoothed_score": 0.8}]
    dal = Combo([("main", Candidate("Dal tadka", "dal", "main"))], None)
    f, ev = fit(dal)
    assert f == round((2.0 - 1) / 1.5, 3) and ev == "You often have dal in the evening (5 meals)"
    dosa = Combo([("main", Candidate("Masala dosa", "dosa", "main"))], None)
    assert fit(dosa) == (0.6, "you told us: I love dosa")
    fit.stats = []                                                       # rejected patterns are filtered at load
    assert fit(dal) == (0.0, None)


def test_ipinfo_provider_shape_and_private_ips():
    seen = []

    def handler(req):
        seen.append(str(req.url))
        return httpx.Response(200, json={"ip": "1.2.3.4", "city": "Bengaluru", "region": "Karnataka", "country": "IN"})
    geo = IpinfoGeo("tok", client=httpx.Client(transport=httpx.MockTransport(handler)))
    p = geo.lookup("1.2.3.4")
    assert (p.country, p.state, p.city) == ("IN", "KA", "Bengaluru") and "token=tok" in seen[0]
    geo.lookup("1.2.3.4")
    assert len(seen) == 1                                                # cached
    assert public_ip("10.1.2.3") is None and public_ip("127.0.0.1") is None and public_ip("8.8.8.8") == "8.8.8.8"
    assert public_ip("not-an-ip") is None
