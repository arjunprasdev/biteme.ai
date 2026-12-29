"""B3 checks that need no database: resilience, registry vs contract, parsers, step hashing."""
import time

import pytest

import app.api.v3.runtime  # noqa: F401  (registers actions + task kinds)
from app.actions.registry import REGISTRY, tool_schemas
from app.domain.contracts import ACTIONS, ACTIONS_BY_NAME
from app.domain.vocab import ActionRisk
from app.providers.resilience import CircuitBreaker, CircuitOpen, Policy, ProviderTimeout, call_with_timeout
from app.tasks.log_draft import parse_parts
from app.tasks.menu_review import TextMenuReader
from app.tasks.runner import TASKS, step_hash


def test_registry_covers_contract_exactly():
    assert set(REGISTRY) == set(ACTIONS_BY_NAME)
    for a in ACTIONS:
        d = REGISTRY[a.name]
        assert d.risk == a.risk
        assert set(d.args_model.model_fields) == set(a.args), f"{a.name}: args drift from CONTRACTS §4.4"
        if d.implemented and a.risk == ActionRisk.reversible_write and a.name != "undo":
            assert d.inverse is not None, f"{a.name} needs an inverse"
    assert all(s["parameters"]["type"] == "object" for s in tool_schemas())


def test_task_kinds_registered():
    assert {"menu_review", "log_draft"} <= set(TASKS)
    assert TASKS["menu_review"].resume_keys == frozenset({"edits"})


def test_step_hash_chains():
    a1 = step_hash("", "read", {"p": 1}); b1 = step_hash(a1, "review", {"edits": None})
    b2 = step_hash(a1, "review", {"edits": [1]})
    assert b1 != b2 and step_hash(b1, "match", None) != step_hash(b2, "match", None)
    assert step_hash("", "read", {"p": 1}) == a1


def test_breaker_opens_half_opens_and_closes():
    now = [0.0]
    b = CircuitBreaker("x", Policy(timeout=1, failure_threshold=2, reset_after=10), clock=lambda: now[0])

    def boom():
        raise TimeoutError("slow")
    for _ in range(2):
        with pytest.raises(TimeoutError):
            b.call(boom)
    assert b.state == "open"
    with pytest.raises(CircuitOpen):
        b.call(lambda: 1)
    now[0] = 11
    with pytest.raises(TimeoutError):              # probe fails -> open again
        b.call(boom)
    assert b.state == "open"
    now[0] = 22
    assert b.call(lambda: 42) == 42 and b.state == "closed"


def test_breaker_ignores_client_errors():
    b = CircuitBreaker("y", Policy(timeout=1, failure_threshold=1))

    class Bad(Exception):
        status_code = 400
    with pytest.raises(Bad):
        b.call(lambda: (_ for _ in ()).throw(Bad()))
    assert b.state == "closed"


def test_call_with_timeout():
    t = time.monotonic()
    with pytest.raises(ProviderTimeout):
        call_with_timeout("p", time.sleep, 0.1, 2)
    assert time.monotonic() - t < 1
    assert call_with_timeout("p", lambda: 7, 1) == 7


def test_parse_parts():
    assert parse_parts("2 chapati, a bowl of dal and rice 150g") == [
        {"dish": "chapati", "portion": "2 piece"}, {"dish": "dal", "portion": "a bowl"},
        {"dish": "rice", "portion": "150 g"}]
    assert parse_parts("masala dosa with coffee") == [{"dish": "masala dosa", "portion": None},
                                                      {"dish": "coffee", "portion": None}]
    assert parse_parts(" , ") == []
    # B7: whole spoken sentences
    assert parse_parts("I had 2 chapati and dal for dinner") == [{"dish": "chapati", "portion": "2 piece"},
                                                                 {"dish": "dal", "portion": None}]
    assert parse_parts("Okay, I ate 3 idli for breakfast today") == [{"dish": "idli", "portion": "3 piece"}]


def test_text_menu_reader():
    items = TextMenuReader().read_text("Paneer Tikka (320 kcal) ..... 280\nMasala Dosa - ₹120\n\n12")
    assert [i["name"] for i in items] == ["Paneer Tikka", "Masala Dosa"]
    assert items[0]["declared_kcal"] == 320 and items[0]["price"] == 280 and items[1]["price"] == 120
