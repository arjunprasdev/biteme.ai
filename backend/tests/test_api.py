import os

os.environ["DEV_AUTH_BYPASS"] = "true"
os.environ["SARVAM_API_KEY"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()
from app.main import create_app  # noqa: E402
from tests.fakes import fake_repos  # noqa: E402

U = "22222222-2222-2222-2222-222222222222"
H = {"X-Dev-User": U}


def client():
    app = create_app(with_lifespan=False)
    app.state.repos = fake_repos()
    return TestClient(app)


def test_end_to_end_home_log_today():
    c = client()
    r = c.put("/api/me/profile", headers=H, json={"sex": "male", "birth_year": 1994, "height_cm": 175, "weight_kg": 80,
                                                  "diet_pref": "eggetarian", "goal_type": "gain_muscle",
                                                  "complete_onboarding": True})
    assert r.status_code == 200 and r.json()["goal"]["type"] == "gain_muscle"
    env = c.post("/api/home-recommendations", headers=H, json={"text": "egg curry, chapati"}).json()
    assert env["kind"] == "home" and env["tiers"]["best"] and env["followup"]
    parsed = c.post("/api/intake/parse", headers=H, json={"text": "2 chapati and 1 katori egg curry"}).json()
    assert len(parsed["items"]) == 2
    r = c.post("/api/meals", headers=H, json={"slot": "dinner", "items": parsed["items"]})
    assert r.status_code == 201
    today = r.json()["today"]
    assert today["consumed"]["kcal"] > 300 and today["meals_by_slot"]["dinner"]
    mid = today["meals_by_slot"]["dinner"][0]["id"]
    assert c.delete(f"/api/meals/{mid}", headers=H).json()["ok"]
    assert c.get("/api/intake/today", headers=H).json()["consumed"]["kcal"] == 0


def test_voice_text_fallback_routes_intents():
    c = client()
    c.put("/api/me/profile", headers=H, json={"diet_pref": "veg", "goal_type": "eat_balanced"})
    r = c.post("/api/voice/text", headers=H, json={"text": "I had 2 idli and sambar"}).json()
    assert r["intent"] == "log_meal" and r["card"]["type"] == "log_confirm"
    r = c.post("/api/voice/text", headers=H, json={"text": "how many calories left today"}).json()
    assert r["intent"] == "intake_query"


def test_auth_required():
    c = client()
    r = c.get("/api/intake/today")
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"


def test_minors_rejected_with_error_envelope():
    from datetime import date
    r = client().put("/api/me/profile", headers=H, json={"birth_year": date.today().year - 15})
    assert r.status_code == 422
    assert r.json()["error"] == {"code": "invalid_request", "message": "birth_year: BiteMe.ai is for adults (18+)."}


def test_past_day_logging_updates_day_view_and_habit_garden():
    from datetime import date, timedelta
    c = client()
    c.put("/api/me/profile", headers=H, json={"sex": "female", "birth_year": 1995, "height_cm": 162, "weight_kg": 64,
                                              "diet_pref": "veg", "goal_type": "lose_weight",
                                              "complete_onboarding": True})
    # Schedule a recommendation follow-up for today; logging a past date must NOT cancel it.
    env = c.post("/api/home-recommendations", headers=H, json={"text": "rajma"}).json()
    rid = env["followup"]["reminder_id"]

    today_iso = c.get("/api/intake/today", headers=H).json()["date"]
    today_d = date.fromisoformat(today_iso)

    # Future dates are rejected on both logging and viewing.
    future = (today_d + timedelta(days=1)).isoformat()
    assert c.post("/api/meals", headers=H, json={
        "slot": "lunch", "local_date": future,
        "items": [{"name": "Dal", "nutrition": {"kcal": 200, "protein_g": 10}}]
    }).status_code == 422
    assert c.get(f"/api/intake/today?date={future}", headers=H).status_code == 422

    # Log 3 past days (including one older than 28 days) -> Habit Garden grows to 'warming' with insights.
    for delta in (2, 10, 35):
        past = (today_d - timedelta(days=delta)).isoformat()
        r = c.post("/api/meals", headers=H, json={
            "slot": "lunch", "local_date": past, "location": "restaurant",
            "items": [
                {"name": "Samosa", "nutrition": {"kcal": 850, "protein_g": 12}},
                {"name": "Dal Tadka", "nutrition": {"kcal": 750, "protein_g": 18}},
            ],
        })
        assert r.status_code == 201 and r.json()["local_date"] == past

    # Today's intake is still 0 and today's follow-up reminder is still open (not cancelled by past-day logs).
    assert c.get("/api/intake/today", headers=H).json()["consumed"]["kcal"] == 0
    assert c.get(f"/api/reminders/{rid}", headers=H).json()["answerable"] is True

    # Past day view returns that day's logged meal and totals.
    d35 = (today_d - timedelta(days=35)).isoformat()
    past_view = c.get(f"/api/intake/today?date={d35}", headers=H).json()
    assert past_view["date"] == d35 and past_view["consumed"]["kcal"] == 1600
    assert len(past_view["meals_by_slot"]["lunch"]) == 1

    # Habit Garden reflects all 3 past days (even >28 days old) and generates insights with meal evidence.
    habits = c.get("/api/habits", headers=H).json()
    assert habits["stats"]["days_logged_total"] == 3
    assert habits["stats"]["days_logged_28"] == 2
    assert habits["stats"]["confidence"] == "warming"
    insight_ids = {i["id"] for i in habits["insights"]}
    assert "protein_gap" in insight_ids and "eats_out" in insight_ids
    assert all(i.get("meal_ids") for i in habits["insights"] if i["id"] in ("protein_gap", "eats_out"))

    # Timeline supports wide lookback so older past meals appear.
    assert len(c.get("/api/meals?days=3650", headers=H).json()) == 3
