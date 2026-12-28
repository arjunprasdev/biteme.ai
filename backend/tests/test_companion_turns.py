from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.api.deps import sarvam_dep, sarvam_optional
from tests.mobile_server import fixture_app


@pytest.mark.parametrize("spoken", [True, False])
@pytest.mark.parametrize(("detected", "selection", "target"), [
    ("en-IN", "hi-IN", "hi-IN"), ("hi-IN", "auto", "hi-IN"), ("hi-IN", "en-IN", "en-IN"),
])
def test_reply_language_is_independent_of_input(spoken, detected, selection, target):
    app = fixture_app()
    provider = AsyncMock()
    app.dependency_overrides[sarvam_dep] = lambda: provider
    app.dependency_overrides[sarvam_optional] = lambda: provider
    transcript = "scan a menu" if detected == "en-IN" else "मेन्यू पढ़िए"
    provider.stt.return_value = SimpleNamespace(transcript=transcript, language_code=detected)
    provider.detect_language.return_value = detected
    provider.translate.side_effect = lambda text, source, target: "scan a menu" if target == "en-IN" else "मेन्यू दिखाइए।"
    provider.chat_json.return_value = {"intent": "menu_scan"}
    provider.tts.return_value = b"spoken reply"
    client = TestClient(app)
    if spoken:
        response = client.post("/api/voice/turn", data={"language": selection},
                               files={"audio": ("voice.wav", bytes(1200), "audio/wav")})
        assert provider.stt.await_args.kwargs["language_code"] == "unknown"
    else:
        response = client.post("/api/voice/text", json={"text": transcript, "language": selection})
        provider.detect_language.assert_awaited_once_with(transcript)
    assert response.status_code == 200
    turn = response.json()
    assert (turn["language"], turn["reply_language"]) == (detected, target)
    assert turn["card"]["action"] == "open_scan" and turn["transcript_en"] == "scan a menu"
    assert turn["reply_text"] == ("मेन्यू दिखाइए।" if target == "hi-IN" else turn["reply_text_en"])
    if spoken:
        provider.tts.assert_awaited_once_with(turn["reply_text"], language_code=target)
        assert turn["audio_b64"]
    else:
        provider.tts.assert_not_awaited()
        assert turn["audio_b64"] is None


def test_unknown_food_preview_can_be_chosen_without_rerunning_estimate():
    app = fixture_app()
    provider = AsyncMock()
    provider.chat_json.side_effect = [
        {"dishes": ["Teff injera", "Fonio pilaf"]},
        {"items": [{"name": "Fonio pilaf", "kcal": 340}, {"name": "Teff injera", "kcal": 210}]},
    ]
    app.dependency_overrides[sarvam_optional] = lambda: provider
    client = TestClient(app)
    preview = client.get("/api/home-preview").json()
    options = {i["name"]: i for group in preview["tiers"].values() for i in group}
    assert options["Teff injera"]["nutrition"]["kcal"] == 210
    assert options["Teff injera"]["provenance"] == "estimate"
    choice = {"name": "Teff injera", "preview_id": preview["context"]["preview_id"]}
    assert client.post("/api/home-choice", json=choice).status_code == 200
    assert provider.chat_json.await_count == 2
    assert client.get("/api/meals").json() == []


def test_question_about_an_unknown_dish_is_not_an_intake_query_or_log():
    app = fixture_app()
    provider = AsyncMock()
    provider.detect_language.return_value = "en-IN"
    provider.chat_json.side_effect = [
        {"intent": "food_question", "text": "one serving of fonio pilaf"},
        {"items": [{"name": "Fonio pilaf", "quantity": 1, "unit": "serving"}]},
        {"items": [{"name": "Fonio pilaf", "kcal": 340, "protein_g": 8}]},
    ]
    app.dependency_overrides[sarvam_optional] = lambda: provider
    client = TestClient(app)
    turn = client.post("/api/voice/text", json={"text": "How much protein is in fonio pilaf?"}).json()
    assert turn["intent"] == "food_question"
    assert "8 g protein" in turn["reply_text"] and "AI estimate" in turn["reply_text"]
    assert client.get("/api/meals").json() == []
