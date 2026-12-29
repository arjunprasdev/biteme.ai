"""Router heuristics (fast path + slots) and the Decisions API promotion rule. No DB."""
import pytest

from app.assistant.router import FAST_CONF, Router, heuristic

FAST = [
    ("I want teriyaki noodles", "recommend_meals", {"context": "home", "anchor": "teriyaki noodles"}),
    ("I want teriyaki noodles for dinner", "recommend_meals", {"context": "home", "slot": "dinner",
                                                               "anchor": "teriyaki noodles"}),
    ("I'd like paneer butter masala for dinner", "recommend_meals", {"context": "home", "slot": "dinner",
                                                                     "anchor": "paneer butter masala"}),
    ("what should I eat for dinner", "recommend_meals", {"context": "home", "slot": "dinner"}),
    ("what should I cook tonight, something high protein", "recommend_meals", {"context": "home", "slot": "dinner"}),
    ("undo that", "undo", {}),
    ("open the habit garden", "navigate", {"screen": "garden"}),
    ("open camera", "open_camera", {}),
    ("let me scan the menu", "open_camera", {}),
    ("how much protein do I have left today", "get_day", {}),
    ("how many calories in a masala dosa", "resolve_nutrition", {"dish": "masala dosa"}),
    ("what is in a bisi bele bath", "explain_dish", {"dish": "bisi bele bath"}),
    ("which is better, idli or dosa", "compare", {"a": "idli", "b": "dosa"}),
    ("can I make biryani fit my diet today", "make_it_fit", {"dish": "biryani"}),
    ("I had two chapatis and dal for lunch", "draft_log", {"text": "I had two chapatis and dal for lunch",
                                                           "slot": "lunch"}),
    ("log a cappuccino from third wave", "draft_log", {"text": "a cappuccino from third wave"}),
    ("do I have any pending follow ups", "list_followups", {}),
    ("what is my current goal", "get_profile", {}),
]


@pytest.mark.parametrize("text,tool,args", FAST)
def test_fast_path(text, tool, args):
    r = heuristic(text)
    assert r.fast and r.tool == tool and r.args == args and r.confidence >= FAST_CONF


@pytest.mark.parametrize("text", ["I want to lose weight", "I want to log 2 idli", "what did I eat in Goa last month",
                                  "I'm at a cafe, what should I order from this menu",
                                  "change my goal to muscle gain", "I don't eat mushrooms, remember that"])
def test_goes_to_orchestrator(text):
    assert not heuristic(text).fast


def test_confirm_needs_open_draft():
    assert not heuristic("yes save it").fast
    r = heuristic("yes save it", {"open_draft_id": "d-1"})
    assert r.fast and r.tool == "confirm_log" and r.args == {"draft_id": "d-1"}


def test_eat_out_keeps_args_as_hint():
    r = heuristic("I want masala dosa at this restaurant")
    assert not r.fast and r.intent == "recommend_eat_out" and r.hints["args"]["anchor"] == "masala dosa"


def test_smalltalk_template():
    r = heuristic("thanks")
    assert r.fast and r.tool is None and r.reply


class FakeDecisions:
    def __init__(self, choice, conf, boom=False):
        self.choice, self.conf, self.boom, self.n = choice, conf, boom, 0

    def choose(self, state, criteria, instructions):
        self.n += 1
        if self.boom:
            raise TimeoutError("router down")
        return self.choice, self.conf


def test_decisions_only_in_decisions_mode_and_only_for_unknown():
    d = FakeDecisions("get_day", 0.95)
    assert Router(d, mode="heuristics").route("how's my day looking honestly").intent == "unknown" and d.n == 0
    r = Router(d, mode="decisions").route("how's my day looking honestly")
    assert r.fast and r.tool == "get_day" and r.source == "decisions"
    Router(d, mode="decisions").route("undo that")
    assert d.n == 1                                    # heuristic fast path never calls the API


def test_decisions_slot_intent_is_only_a_hint_and_failure_is_harmless():
    r = Router(FakeDecisions("compare", 0.99), mode="decisions").route("hmm dosa vs that other one")
    assert not r.fast and r.hints == {"intent": "compare"}
    r = Router(FakeDecisions("get_day", 0.5), mode="decisions").route("day check?")
    assert not r.fast
    r = Router(FakeDecisions(None, None, boom=True), mode="decisions").route("day check?")
    assert r.intent == "unknown" and not r.fast
