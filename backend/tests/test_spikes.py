import asyncio
import json

import httpx
import pytest

from spikes._common import NetworkBlocked, Report, call, load_json, load_jsonl
from spikes._menu import score_items
from spikes.chat import merge_tool_call_deltas

PHASE_B0_INTENTS = [
    "recommend_home", "recommend_eat_out", "scan_menu", "make_it_fit", "compare", "what_if", "resolve_nutrition",
    "explain_dish", "draft_log", "confirm_log", "delete_meal", "get_day", "list_followups", "answer_followup",
    "dismiss_followup", "recall", "my_patterns", "remember_preference", "get_profile", "update_goal",
    "set_quiet_hours", "navigate", "open_camera", "undo", "smalltalk",
]


def test_router_eval_covers_exactly_the_contract_intents():
    intents = load_json("intents.json")["intents"]
    assert list(intents) == PHASE_B0_INTENTS
    counts: dict[str, int] = {}
    for row in load_jsonl("router_eval.jsonl"):
        counts[row["intent"]] = counts.get(row["intent"], 0) + 1
    assert set(counts) == set(intents)
    assert min(counts.values()) >= 3


def test_streamed_parallel_tool_calls_are_reassembled_by_index():
    calls: dict[int, dict] = {}
    merge_tool_call_deltas(calls, [{"index": 0, "id": "a", "function": {"name": "get_day", "arguments": ""}}])
    merge_tool_call_deltas(calls, [{"index": 1, "id": "b", "function": {"name": "resolve_nutrition", "arguments": '{"di'}}])
    merge_tool_call_deltas(calls, [{"index": 0, "function": {"arguments": "{}"}},
                                   {"index": 1, "function": {"arguments": 'sh": "idli"}'}}])
    assert [(c["id"], c["name"], json.loads(c["arguments"])) for c in calls.values()] == [
        ("a", "get_day", {}), ("b", "resolve_nutrition", {"dish": "idli"})]


def test_proxy_block_page_aborts_instead_of_being_parsed():
    page = "<html><input name='policy_name' value='SWG-Block-Any-Gen-AI-Unapproved'/></html>"
    transport = httpx.MockTransport(lambda req: httpx.Response(403, text=page, headers={"content-type": "text/html"}))

    async def go():
        async with httpx.AsyncClient(transport=transport, base_url="https://api.sarvam.ai") as client:
            await call(client, "GET", "/v2/models")

    with pytest.raises(NetworkBlocked, match="SWG-Block-Any-Gen-AI-Unapproved"):
        asyncio.run(go())

    report = Report("t", secret="sk-secret")
    with report.step("isolated failure"):
        raise ValueError("bad sk-secret response")
    assert report.facts[-1].status == "failed" and "sk-secret" not in report.errors[0]["error"]
    with pytest.raises(NetworkBlocked), report.step("blocked"):
        raise NetworkBlocked("proxy")


def test_menu_scoring_matches_fuzzy_names_and_checks_fields():
    truth = [{"section": "Starters", "name": "Paneer Tikka", "price": 320, "declared_kcal": 410, "veg_flag": "veg"},
             {"section": "Starters", "name": "Chicken Tikka", "price": 380, "declared_kcal": None, "veg_flag": "nonveg"}]
    items = [{"name": "PANEER TIKKA", "section": "starters", "price": "320", "declared_kcal": 400, "veg_flag": "veg"},
             {"name": "Garlic Naan", "price": 70}]
    s = score_items(items, truth)
    assert (s["name_recall"], s["name_precision"], s["price_accuracy"], s["kcal_accuracy"]) == (0.5, 0.5, 1.0, 0.0)
    assert s["missed"] == ["Chicken Tikka"]
