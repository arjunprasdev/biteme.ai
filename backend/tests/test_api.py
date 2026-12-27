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
