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
