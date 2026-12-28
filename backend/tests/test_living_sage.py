from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from tests.mobile_server import fixture_app


def test_review_choice_and_partial_confirmation():
    client = TestClient(fixture_app())
    review = client.post("/api/menu-review", data={"menu_text": "Rajma 120\nChapati 25"}).json()
    review["items"][0]["name"] = "Dal Tadka"
    result = client.post("/api/verified-menu", json=review).json()
    pick = result["tiers"]["best"][0]
    reminder = result["followup"]["reminder_id"]
    url = f"/api/reminders/{reminder}"
    assert client.put(url + "/choice", json={"item_id": pick["id"]}).json()["ok"]
    today = client.get("/api/intake/today").json()
    assert today["consumed"]["kcal"] == 0
    assert today["pending_followups"][0]["chosen_name"] == pick["name"]
    assert client.get(url).json()["chosen_id"] == pick["id"]
    meal = {"slot": "lunch", "items": [{**pick, "servings": 0.5,
            "nutrition": {"kcal": pick["nutrition"]["kcal"] / 2}, "reco_item_id": pick["id"]}]}
    assert client.post(url + "/answer", json=meal).status_code == 200
    assert client.post(url + "/answer", json=meal).status_code == 409
    assert len(client.get("/api/meals").json()) == 1


def test_preview_read_only_and_home_choice():
    c = TestClient(fixture_app())
    pick = c.get("/api/home-preview").json()["tiers"]["best"][0]
    assert c.get("/api/intake/today").json()["next_followup_at"] is None
    assert c.post("/api/home-choice", json={"food_id": pick["food_id"]}).status_code == 200
    assert not c.get("/api/meals").json()
    assert c.get("/api/intake/today").json()["pending_followups"][0]["chosen_name"] == pick["name"]


def test_disputed_nudge_survives_rebuild():
    c = TestClient(fixture_app())
    for day in range(1, 5):
        c.post("/api/meals", json={"slot": "lunch", "eaten_at": (datetime.now(timezone.utc)-timedelta(days=day)).isoformat(),
                                   "items": [{"name": "Samosa", "nutrition": {"kcal": 250}}]})
    assert c.put("/api/habits/protein_gap/feedback", json={"accurate": False}).status_code == 200
    c.post("/api/habits/rebuild")
    assert "protein_gap" not in [i["id"] for i in c.get("/api/intake/today").json()["habit"]["insights"]]
    assert next(i for i in c.get("/api/habits").json()["insights"] if i["id"] == "protein_gap")["accurate"] is False


def test_profile_preferences_and_meal_routine():
    from datetime import timezone

    from app.services.timeutil import slot_for
    c = TestClient(fixture_app())
    data = {"avoided_foods": ["paneer"], "cuisines": ["Punjabi"], "meal_times": {"lunch": "11:00"}}
    saved = c.put("/api/me/profile", json=data)
    assert saved.status_code == 200
    assert saved.json()["profile"]["cuisines"] == ["Punjabi"]
    preview = c.get("/api/home-preview").json()
    assert any(x["reason"] == "You avoid paneer" for x in preview["excluded"])
    assert slot_for(datetime(2026, 1, 1, 10, tzinfo=timezone.utc), "UTC", data["meal_times"]) == "lunch"
    assert c.put("/api/me/profile", json={"meal_times": {"lunch": "28:00"}}).status_code == 422


def test_migration_005_with_existing_rows():
    """Opt-in: temporary tables only, shadowing the two migration targets in pg_temp."""
    import os
    from pathlib import Path

    import psycopg
    import pytest

    url = os.environ.get("MIGRATION_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set MIGRATION_TEST_DATABASE_URL for the temporary-table upgrade test")
    sql = (Path(__file__).resolve().parents[2] / "supabase/migrations/005_habit_feedback.sql").read_text()
    sql = sql.replace("public.habit_profiles", "pg_temp.habit_profiles").replace("public.profiles", "pg_temp.profiles")
    with psycopg.connect(url, connect_timeout=10) as conn:
        conn.execute("create temporary table habit_profiles (user_id int primary key, stats jsonb)")
        conn.execute("create temporary table profiles (user_id int primary key, display_name text)")
        conn.execute("insert into habit_profiles values (1, '{}')")
        conn.execute("insert into profiles values (1, 'Mira')")
        conn.execute(sql)
        conn.execute(sql)
        assert conn.execute("select feedback from pg_temp.habit_profiles").fetchone() == ({},)
        assert conn.execute("select display_name, avoided_foods, cuisines, meal_times from pg_temp.profiles").fetchone() == ("Mira", [], [], {})
        conn.rollback()


def test_target_edit_preserves_safety_floor_and_updates_today():
    c = TestClient(fixture_app())
    profile = c.put("/api/me/profile", json={"goal_type": "maintain", "sex": "male"}).json()
    values = {**profile["goal"]["targets"], "protein_g": 83}
    assert c.put("/api/me/targets", json={**values, "kcal": 500}).status_code == 400
    assert c.put("/api/me/targets", json=values).status_code == 200
    assert c.get("/api/intake/today").json()["targets"]["protein_g"] == 83


def test_recipe_reference():
    app = fixture_app()
    app.state.repos.foods.ingredients[1] = ["rice", "curd"]
    c = TestClient(app)
    res = c.get("/api/foods/1/reference").json()
    assert [row["ingredient"] for row in res["ingredients"]] == ["rice", "curd"]
    assert c.get("/api/foods/999999/reference").status_code == 404
