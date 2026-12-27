import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.domain.models import Candidate, MealItemIn, MealLogIn, Nutrition
from app.providers.push import PushResult
from app.services.habit.context import build_context, meal_budget
from app.services.habit.profile_builder import build_habit_profile
from app.services.habit.targets import compute_targets
from app.services.intake import service
from app.services.intake.parser import heuristic_parse, parse_meal_text
from app.services.recommendation.engine import RankInput, rank
from app.services.recommendation.home import HomeRequest, home_recommend
from app.services.reminders.dispatcher import dispatch_due
from app.services.timeutil import shift_out_of_quiet
from tests.fakes import fake_repos

U = "11111111-1111-1111-1111-111111111111"
run = asyncio.run


def setup_user(repos, **kw):
    async def go():
        await repos.users.upsert_profile(U, {"sex": "female", "birth_year": 1995, "height_cm": 162, "weight_kg": 68,
                                             "activity_level": "light", "diet_pref": kw.get("diet", "veg"),
                                             "allergies": kw.get("allergies", [])}, mark_onboarded=True)
        p = await repos.users.get_profile(U)
        await repos.users.set_goal(U, kw.get("goal", "lose_weight"), compute_targets(p, kw.get("goal", "lose_weight")).model_dump())
    run(go())


def cand(name, kcal, p, tags=(), diet="veg", **n):
    return Candidate(ref=name, name=name, nutrition=Nutrition(kcal=kcal, protein_g=p, **n), provenance="demo",
                     tags=list(tags), diet=diet)


# ---------- targets / budget ----------
def test_targets_floor_and_goal():
    t = compute_targets({"sex": "female", "birth_year": 1960, "height_cm": 150, "weight_kg": 45,
                         "activity_level": "sedentary"}, "lose_weight")
    assert t.kcal >= 1200
    g = compute_targets({"sex": "male", "birth_year": 1995, "height_cm": 178, "weight_kg": 75}, "gain_muscle")
    assert g.protein_g == 120


def test_weight_loss_target_never_below_bmr():
    from datetime import date
    p = {"sex": "female", "birth_year": 1995, "height_cm": 162, "weight_kg": 68, "activity_level": "sedentary"}
    bmr = 10 * 68 + 6.25 * 162 - 5 * (2026 - 1995) - 161
    assert compute_targets(p, "lose_weight", today=date(2026, 12, 26)).kcal == round(bmr)


def test_fuzzy_match_never_makes_meat_dish_veg():
    from app.services.nutrition.matcher import food_to_candidate
    paneer = {"id": 1, "name": "Paneer Tikka", "diet": "veg", "serving_g": 150, "kcal_100": 200}
    assert food_to_candidate(paneer, name="Chicken Tikka").diet == "nonveg"
    assert food_to_candidate(dict(paneer, name="Dhokla", diet="jain"), name="Khaman Dhokla").diet == "jain"
    chapati = {"id": 2, "name": "Chapati", "diet": "vegan", "serving_g": 40, "kcal_100": 264}
    assert food_to_candidate(chapati, name="Butter Roti").diet == "veg"
    assert food_to_candidate(chapati).diet == "vegan"
    assert food_to_candidate(dict(chapati, diet="jain"), name="Onion Roti").diet == "veg"


def test_menu_item_cleaning():
    from app.services.menu.pipeline import clean_item
    it = clean_item({"name": " Paneer Tikka ", "price": "₹1,250/-", "declared_kcal": "5000 kcal"})
    assert it == {"name": "Paneer Tikka", "price": 1250.0, "declared_kcal": None}
    assert clean_item({"name": "Dal", "price": None, "declared_kcal": 320})["declared_kcal"] == 320


def test_meal_budget_shrinks_when_overate():
    t = {"kcal": 1800}
    fresh = meal_budget(t, {"kcal": 0}, "lunch")
    heavy = meal_budget(t, {"kcal": 1500}, "lunch")
    assert fresh > heavy >= 150


# ---------- engine ----------
def test_engine_filters_diet_and_allergy_and_ranks_goal_aware():
    ri = RankInput(goal_type="lose_weight", diet_pref="veg", allergies=["peanut"],
                   targets={"kcal": 1700, "sugar_g": 25, "sodium_mg": 2000, "carbs_g": 210}, meal_budget_kcal=550,
                   slot="lunch", nudges=["protein"], mode="restaurant")
    cs = [cand("Paneer tikka", 320, 21, ("grilled",)), cand("Butter chicken", 330, 20, diet="nonveg"),
          cand("Peanut chaat", 250, 9), cand("Samosa", 300, 5, ("fried",)), cand("Dal tadka", 160, 9, fibre_g=5),
          cand("Gulab jamun", 260, 3, ("sweet", "fried"), sugar_g=29)]
    tiers, excluded = rank(cs, ri)
    names = [i.name for t in tiers.values() for i in t]
    assert "Butter chicken" not in names and "Peanut chaat" not in names
    assert {e["reason"] for e in excluded} == {"Not veg", "Contains peanut"}
    assert tiers["best"][0].name == "Paneer tikka"
    assert names.index("Gulab jamun") > names.index("Dal tadka")
    assert all(i.reasons for t in tiers.values() for i in t)


# ---------- intake parsing ----------
def test_heuristic_parse_units():
    items = heuristic_parse("2 chapati, a katori of dal tadka and some dahi")
    assert items[0] == {"name": "chapati", "quantity": 2.0, "unit": "serving"}
    assert items[1]["unit"] == "katori" and items[1]["name"] == "dal tadka"
    assert heuristic_parse("1 serving hot tea")[0] == {"name": "hot tea", "quantity": 1.0, "unit": "serving"}


def test_parse_meal_text_matches_reference_without_llm():
    repos = fake_repos()
    items, _ = run(parse_meal_text(repos, None, "2 roti, 1 katori dal tadka"))
    assert items[0].matched_name == "Chapati" and items[0].servings == 2
    assert round(items[0].nutrition.kcal) == round(264 * 0.8)
    assert items[1].quantity_g == 150 and items[1].provenance == "demo"


def test_food_search_uses_recipe_ingredients():
    repos = fake_repos()
    paneer = next(f for f in repos.foods.rows if f["name"] == "Paneer Tikka")
    repos.foods.ingredients[paneer["id"]] = ["fennelseed", "cottage cheese"]
    matches = run(repos.foods.by_tokens(["fennelseed"]))
    assert [f["id"] for f in matches] == [paneer["id"]]


def test_indb_per_serving_values_are_used_without_reconstructing_from_calories():
    from app.services.nutrition.matcher import food_nutrition
    food = {"serving_g": 450, "kcal_100": 23.2, "protein_100": 0.6,
            "kcal_serving": 104.2, "protein_serving": 2.9}
    assert food_nutrition(food).kcal == 104.2
    assert food_nutrition(food).protein_g == 2.9
    assert food_nutrition(food, 100).kcal == 23.2


# ---------- logging -> today -> habit profile ----------
def _log(repos, slot, names_kcal, when, **kw):
    items = [MealItemIn(name=n, nutrition=Nutrition(kcal=k, protein_g=p)) for n, k, p in names_kcal]
    return run(service.log_meal(repos, U, MealLogIn(slot=slot, items=items, eaten_at=when, **kw), now=when))


def test_log_meal_updates_today_and_cancels_followup():
    repos = fake_repos()
    setup_user(repos)
    now = datetime.now(timezone.utc)
    env = run(home_recommend(repos, None, U, HomeRequest(dishes=["rajma"])))
    assert env.followup and env.tiers["best"]
    _log(repos, "lunch", [("Rajma", 190, 10), ("Steamed rice", 195, 4)], now)
    t = run(service.today(repos, U, now=now))
    assert t["consumed"]["kcal"] == 385
    assert sum(len(v) for v in t["meals_by_slot"].values()) == 1
    assert repos.reminders.rows[env.followup["reminder_id"]]["status"] == "cancelled"
    assert repos.habits.rows[U]["stats"]["days_logged_28"] == 1


def test_habit_profile_detects_protein_gap_and_fried():
    today = datetime(2026, 12, 25, tzinfo=timezone.utc).date()
    meals = []
    for d in range(1, 6):
        day = today - timedelta(days=d)
        meals.append({"local_date": day, "eaten_at": datetime(day.year, day.month, day.day, 7, 30, tzinfo=timezone.utc),
                      "slot": "lunch", "location": "restaurant",
                      "items": [{"name": "Samosa", "tags": ["fried"], "nutrition": {"kcal": 900, "protein_g": 15}},
                                {"name": "Dal", "tags": [], "nutrition": {"kcal": 700, "protein_g": 20}}]})
    stats, ins = build_habit_profile(meals, [], {"kcal": 1700, "protein_g": 80, "sodium_mg": 2000}, today=today,
                                     tzname="Asia/Kolkata")
    assert stats["confidence"] == "warming" and stats["protein_gap_avg"] == 45
    ids = {i["id"] for i in ins}
    assert {"protein_gap", "fried_heavy", "on_track", "eats_out"} <= ids
    assert stats["slot_time_median"]["lunch"] == 13 * 60


def test_context_uses_nudges_only_after_cold_start():
    repos = fake_repos()
    setup_user(repos)
    run(repos.habits.upsert(U, {"confidence": "cold"}, [{"id": "x", "nudge": "protein", "text": "t"}]))
    assert run(build_context(repos, U)).nudges == []
    run(repos.habits.upsert(U, {"confidence": "warming"}, [{"id": "x", "nudge": "protein", "text": "t"}]))
    assert run(build_context(repos, U)).nudges == ["protein"]


# ---------- reminders lifecycle ----------
def test_followup_dispatch_answer_and_expiry():
    repos = fake_repos()
    setup_user(repos)
    env = run(home_recommend(repos, None, U, HomeRequest(dishes=["paneer tikka"])))
    rid = env.followup["reminder_id"]
    due = repos.reminders.rows[rid]["due_at"]

    sent = []

    async def sender(sub, payload):
        sent.append(payload)
        return PushResult(ok=True)

    run(repos.users.add_push_sub(U, "https://push.example/1", "p", "a", None))
    assert run(dispatch_due(repos, now=due - timedelta(minutes=1), sender=sender))["claimed"] == 0
    st = run(dispatch_due(repos, now=due + timedelta(seconds=1), sender=sender))
    assert st["push"] == 1 and sent[0]["url"] == f"/today?log={rid}"
    detail = run(service.reminder_detail(repos, U, rid))
    assert detail["answerable"] and detail["choices"]
    pick = detail["choices"][0]
    run(service.log_meal(repos, U, MealLogIn(slot="dinner", source="followup", reminder_id=rid,
                                             reco_session_id=env.session_id,
                                             items=[MealItemIn(name=pick["name"], reco_item_id=pick["id"],
                                                               nutrition=Nutrition(**pick["nutrition"]))]),
                         now=due + timedelta(minutes=5)))
    assert repos.reminders.rows[rid]["status"] == "answered"
    types = [e["type"] for e in repos.users.events]
    assert "reco_item_chosen" in types and "followup_answered" in types


def test_gone_subscription_removed_and_reminder_falls_back_to_in_app():
    repos = fake_repos()
    setup_user(repos)
    env = run(home_recommend(repos, None, U, HomeRequest(dishes=["idli"])))
    rid = env.followup["reminder_id"]
    run(repos.users.add_push_sub(U, "https://push.example/dead", "p", "a", None))

    async def gone(sub, payload):
        return PushResult(ok=False, gone=True)

    run(dispatch_due(repos, now=repos.reminders.rows[rid]["due_at"] + timedelta(seconds=1), sender=gone))
    assert repos.users.subs == [] and repos.reminders.rows[rid]["channel"] == "in_app"
    exp = repos.reminders.rows[rid]["expires_at"] + timedelta(seconds=1)
    assert run(dispatch_due(repos, now=exp, sender=gone))["expired"] == 1


def test_quiet_hours_shift():
    due = datetime(2026, 12, 25, 17, 30, tzinfo=timezone.utc)  # 23:00 IST
    shifted = shift_out_of_quiet(due, "Asia/Kolkata", "22:00", "07:30")
    assert shifted == datetime(2026, 12, 26, 2, 0, tzinfo=timezone.utc)  # 07:30 IST next day
    ok = datetime(2026, 12, 25, 8, 0, tzinfo=timezone.utc)
    assert shift_out_of_quiet(ok, "Asia/Kolkata", "22:00", "07:30") == ok


def test_home_respects_diet():
    repos = fake_repos()
    setup_user(repos, diet="veg")
    env = run(home_recommend(repos, None, U, HomeRequest(ingredients=["chicken", "paneer"])))
    names = [i.name for t in env.tiers.values() for i in t]
    assert names and not any("chicken" in n.lower() for n in names)


def test_menu_pipeline_with_offline_sarvam():
    from app.services.menu.pipeline import process_scan

    class OfflineSarvam:
        async def doc_parse(self, b, **kw):
            return "STARTERS\nPaneer Tikka ..... 280\nVeg Pakora 180\nMAINS\nDal Makhani 240\nButter Naan 60\nChicken Tikka 320"

        async def chat_json(self, *a, **k):
            raise RuntimeError("offline")

    repos = fake_repos()
    setup_user(repos)
    sid = run(repos.menus.create_scan(U, image_paths=[], raw_text=None, slot="dinner", restaurant_name="Spice Hub"))
    run(process_scan(repos, OfflineSarvam(), user_id=U, scan_id=sid, images=[(b"x", "image/jpeg", "m.jpg")],
                     menu_text=None, restaurant_name="Spice Hub", slot="dinner"))
    scan = repos.menus.scans[sid]
    assert scan["status"] == "done", scan.get("error")
    env = repos.recos.sessions[scan["session_id"]]["envelope"]
    names = [i["name"] for t in env["tiers"].values() for i in t]
    assert "Chicken Tikka" not in names and env["tiers"]["best"][0]["name"] == "Paneer Tikka"
    assert env["headline"] == "Your best bets at Spice Hub"
