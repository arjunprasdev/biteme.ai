"""Offline: wire contracts (no DB)."""
import uuid

import pytest
from pydantic import TypeAdapter, ValidationError

from app.domain.contracts import (ACTIONS, ACTIONS_BY_NAME, V3_ROUTES, Card, EventEnvelope, EventType, Nutrition)
from app.domain.vocab import ActionRisk


def test_nutrition_requires_sources_for_sourced_provenance():
    with pytest.raises(ValidationError):
        Nutrition(kcal=300, provenance="indb", confidence=.9)
    Nutrition(kcal=300, provenance="estimate", confidence=.4, range={"kcal": (250, 350)})
    with pytest.raises(ValidationError):
        Nutrition(kcal=300, provenance="estimate", confidence=.4, range={"kcal": (350, 250)})


def test_card_discriminator_and_combo_rule():
    n = {"kcal": 450, "provenance": "derived", "confidence": .7, "sources": [{"title": "INDB"}]}
    card = TypeAdapter(Card).validate_python({
        "card": "reco_item", "title": "Teriyaki noodles + edamame", "tier": "good", "rank": 1, "is_anchor": True,
        "components": [{"name": "Teriyaki noodles", "role": "main"}, {"name": "Edamame", "role": "side"}],
        "nutrition": n})
    assert card.is_anchor and card.tier == "good"
    with pytest.raises(ValidationError):       # a recommendation is a combo with at least one component
        TypeAdapter(Card).validate_python({"card": "reco_item", "title": "x", "tier": "best", "rank": 1,
                                            "components": [], "nutrition": n})


def test_event_envelope_roundtrip():
    e = EventEnvelope(task_id=uuid.uuid4(), seq=1, type=EventType.value_upgraded, data={"resolution_id": 3})
    j = e.model_dump(mode="json")
    assert j["v"] == 1 and j["type"] == "value.upgraded"
    with pytest.raises(ValidationError):
        EventEnvelope(task_id=uuid.uuid4(), seq=0, type="ack")


def test_action_registry_invariants():
    assert len(ACTIONS) == len(ACTIONS_BY_NAME)
    for a in ACTIONS:
        if a.risk == ActionRisk.reversible_write:
            assert a.inverse, f"{a.name} must define its inverse"
        if a.risk == ActionRisk.confirm_write:
            assert a.name.startswith("delete_"), "confirmation is reserved for irreversible deletion"
    assert not any("agent-tools" in path for _, path in V3_ROUTES)


def test_contracts_md_matches_code():
    """docs/CONTRACTS.md tables are generated from code; fail if someone edits one side only."""
    import re
    from pathlib import Path
    md = (Path(__file__).resolve().parents[2] / "docs" / "CONTRACTS.md").read_text()
    sec44 = md.split("### 4.4 Action Registry")[1].split("### 4.5")[0]
    assert set(re.findall(r"^\| `(\w+)` \|", sec44, re.M)) == set(ACTIONS_BY_NAME)
    sec41 = md.split("### 4.1 Event envelope")[1].split("### 4.2")[0]
    assert set(re.findall(r"^\| `([\w.]+)` \|", sec41, re.M)) == {e.value for e in EventType}
    for _, path in V3_ROUTES:
        assert f"`{path}`" in md
