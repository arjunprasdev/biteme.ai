"""No-DB tests: Sarvam chat SSE/tool-call assembly, critic contract, tool catalogue guard, templates."""
import json

import httpx
import pytest

import app.api.v3.runtime  # noqa: F401 — registers handlers
from app.assistant import prompts
from app.assistant.tools import INTERNAL_AGENT_TOOLS, get_tool, openai_tools, tool_names
from app.providers.resilience import ProviderError, reset_breakers
from app.providers.sarvam_chat import SarvamChat
from app.services.reco.critic import make_critic
from tests.b4_support import FakeChat


def _client(handler):
    c = SarvamChat(api_key="k", base="https://api.test")
    c.http = httpx.Client(transport=httpx.MockTransport(handler), headers={"api-subscription-key": "k"})
    return c


def _sse(chunks):
    return "".join(f"data: {json.dumps(x)}\n\n" for x in chunks) + "data: [DONE]\n\n"


def test_stream_text_and_fragmented_parallel_tool_calls():
    reset_breakers()
    seen = {}

    def h(req):
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, text=_sse([
            {"choices": [{"delta": {"content": "Let me "}}]},
            {"choices": [{"delta": {"content": "check."}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "a", "function": {"name": "get_day", "arguments": ""}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 1, "id": "b", "function": {"name": "resolve_nutrition",
                                                                                     "arguments": "{\"dish\": "}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 1, "function": {"arguments": "\"idli\"}"}}]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}], "usage": {"completion_tokens": 9}}]),
            headers={"content-type": "text/event-stream"})
    deltas = []
    r = _client(h).complete(model="sarvam-105b", messages=[{"role": "user", "content": "hi"}],
                            tools=[{"type": "function", "function": {"name": "get_day", "parameters": {}}}],
                            on_delta=deltas.append)
    assert seen["body"]["reasoning_effort"] is None and seen["body"]["stream"] and seen["body"]["tool_choice"] == "auto"
    assert "".join(deltas) == "Let me check." == r.content
    assert [(t.id, t.name, t.arguments) for t in r.tool_calls] == [("a", "get_day", {}),
                                                                   ("b", "resolve_nutrition", {"dish": "idli"})]
    assert r.finish_reason == "tool_calls" and r.usage == {"completion_tokens": 9}


def test_conversations_model_has_no_reasoning_flag_and_5xx_is_provider_error():
    reset_breakers()
    bodies = []

    def h(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(503, json={"error": "busy"})
    with pytest.raises(ProviderError):
        _client(h).complete(model="sarvam-105b-conversations", messages=[{"role": "user", "content": "x"}])
    assert "reasoning_effort" not in bodies[0]
    reset_breakers()


def test_bad_tool_json_is_flagged_not_crashing():
    reset_breakers()

    def h(req):
        return httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "x", "function": {"name": "compare", "arguments": "{oops"}}]}, "finish_reason": "tool_calls"}]})
    r = _client(h).complete(model="sarvam-105b-conversations", messages=[])
    assert r.tool_calls[0].arguments == {"_unparsed": "{oops"}


def test_critic_uses_structured_output_on_planner():
    chat = FakeChat([json.dumps({"decisions": [{"index": 0, "action": "keep", "note": "Portion looks large"}]})])
    out = make_critic(chat)([{"index": 0, "title": "x", "flags": ["R4"], "nutrition": {}}])
    assert out == [{"index": 0, "action": "keep", "note": "Portion looks large"}]
    call = chat.calls[0]
    assert call["model"] == "sarvam-105b" and call["response_format"]["json_schema"]["strict"] is True


def test_catalogue_guard():
    names = tool_names()
    for n in ("recommend_meals", "make_it_fit", "compare", "what_if", "explain_dish", "resolve_nutrition",
              "draft_log", "confirm_log", "get_day", "undo", "navigate", "delete_history"):
        assert n in names
    assert not set(names) & INTERNAL_AGENT_TOOLS
    assert get_tool("delete_account_data") is None and get_tool("lookup_indb") is None and get_tool("nope") is None
    tools = openai_tools()
    assert {t["function"]["name"] for t in tools} == set(names)
    rm = next(t for t in tools if t["function"]["name"] == "recommend_meals")["function"]
    assert rm["parameters"]["required"] == ["context"] and rm["description"].startswith("[read]")
    assert next(t for t in tools if t["function"]["name"] == "delete_history")["function"]["description"].startswith("[confirm_write]")
    json.dumps(tools)


def test_templates_use_tool_numbers_only():
    card = {"items": [{"title": "Teriyaki noodles + Veg clear soup", "is_anchor": True, "nutrition": {"kcal": 510}},
                      {"title": "Veg ramen + Veg clear soup", "is_anchor": False, "nutrition": {"kcal": 500}}]}
    assert prompts.template_reply("recommend_meals", True, {"card": card}).startswith("Here's Teriyaki noodles")
    day = {"card": {"totals": {"kcal": 1200}, "remaining": {"kcal": 700, "protein_g": 30}}}
    assert prompts.template_reply("get_day", True, day) == "You've had 1,200 kcal today; 700 kcal left and 30 g protein to go."
    assert "Scan or paste" in prompts.template_reply("recommend_meals", False, None, {"code": "menu_not_ready"})
    assert prompts.template_reply("delete_history", False, None, None, {"prompt": "Delete all history?"}) == "Delete all history?"
