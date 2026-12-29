"""B6 offline checks (no DB, no network): privacy guard, draft merge, verifier helpers, agent spec + version,
harness loop, SDK adapter shape, page fetcher."""
import json

import httpx
import pytest

from app.agents import nutrition_research as A
from app.providers.sarvam_managed_agents import ManagedAgentsClient
from app.providers.web_fetch import PageFetcher, domain_of, page_text
from app.services.research import records
from app.services.research.guard import assert_job_clean, identifier_problems
from app.services.research.harness import run_research


def test_guard_flags_identifiers_but_not_food_or_citations():
    assert identifier_problems({"name": "bisi bele bath", "region": "IN-KA-Bengaluru", "grams": 120}) == []
    assert identifier_problems({"url": "https://hebbarskitchen.com/2023/05/rava-idli-recipe-12345678"}) == []
    assert identifier_problems({"name": "for 6f1c2a3b-1111-4a2b-9c3d-123456789abc"}) == ["args.name"]
    assert identifier_problems({"name": "ask a.b@example.com"}) == ["args.name"]
    assert identifier_problems({"note": "call +91 98450 12345"}) == ["args.note"]
    assert identifier_problems({"user_id": 7}) == ["args.user_id"]
    assert identifier_problems({"url": "https://x.in/p?u=a.b@example.com"}) == ["args.url"]
    assert assert_job_clean({"dish": "kothu parotta", "portion": None, "region_key": "IN"})
    with pytest.raises(ValueError):
        assert_job_clean({"dish": "x", "portion": None, "region_key": None, "user_id": "u"})


def L(i, g, name="x"):
    return {"ingredient_id": i, "name": name, "canonical_name": name, "grams": g, "diet_flags": ["veg", "vegan"]}


def test_merge_keeps_majority_ingredients_with_median_grams():
    drafts = [[L(1, 110), L(2, 12), L(3, 40)], [L(1, 120), L(2, 15), L(2, 3)], [L(1, 130), L(2, 18), L(4, 5)]]
    m = {x["ingredient_id"]: x for x in records.merge_drafts(drafts, majority=2)}
    assert set(m) == {1, 2}                         # 3 and 4 appear in only one draft
    assert m[1]["grams"] == 120 and m[2]["grams"] == 18     # draft 2 lists oil twice → summed (15+3)
    assert m[1]["present_in"] == 3


def test_name_consistency_and_diet():
    merged = [{"name": "maida", "canonical_name": "Refined wheat flour (maida)", "diet_flags": ["veg", "vegan"]},
              {"name": "egg", "canonical_name": "Egg", "diet_flags": ["egg"]}]
    assert records.name_consistency("Egg kothu parotta", merged) == []
    assert records.name_consistency("Paneer kothu parotta", merged) == ["missing_key_ingredient:paneer"]
    assert records.diet_of(merged) == "eggetarian"
    assert records.diet_of([merged[0]]) == "vegan"
    assert records.diet_of([{**merged[0], "diet_flags": []}]) is None          # unknown → unset, not guessed


def test_panel_values_must_sit_next_to_their_label():
    t = page_text("<html><style>.a{}</style><tr><td>Energy</td><td>95&nbsp;kcal</td></tr>"
                  "<tr><td>Protein</td><td>2,8 g</td></tr><script>var fat=99</script>")
    assert t == "Energy 95 kcal Protein 2,8 g"
    assert records.value_on_page(t, "kcal", 95) and records.value_on_page(t, "protein_g", 2.8)
    assert not records.value_on_page(t, "fat_g", 99)                       # script text is stripped
    swapped = "Energy 95 kcal Protein 3.1 g Fat 2.8 g"
    assert not records.value_on_page(swapped, "protein_g", 2.8)            # number exists, wrong nutrient
    sat = "Saturated fat 3.1 g Total fat 9 g Trans fat 0 g"
    assert records.value_on_page(sat, "fat_g", 9) and not records.value_on_page(sat, "fat_g", 3.1)
    assert records.value_on_page(sat, "sfa_g", 3.1)
    assert records.value_on_page("Energy 1590 kJ / 380 kcal", "kcal", 380)  # unit-anchored
    assert records.value_on_page("Masala chai 150 ml", "serving_g", 150)
    assert domain_of("https://www.ChaiPoint.com/menu") == "chaipoint.com" and domain_of("ftp://x") is None


def test_spec_tools_builtin_and_version():
    spec = A.build_spec(["Hebbarskitchen.com", "fdc.nal.usda.gov", "hebbarskitchen.com"])
    bt = spec["settings"]["builtin_tools"]
    assert bt["web_search"]["allowed_domains"] == ["fdc.nal.usda.gov", "hebbarskitchen.com"]
    assert bt["schedules"] is False and bt["clarify"] is False and bt["sandbox"] is False
    assert [f["name"] for f in spec["settings"]["functions"]] == list(A.FUNCTION_NAMES) == [
        "lookup_indb", "lookup_usda", "map_ingredients", "compute_nutrition", "submit_food_record"]
    assert "Never state" in A.INSTRUCTIONS and "submit_food_record" in A.INSTRUCTIONS
    v1 = A.agent_version(spec)
    assert v1 == A.agent_version(A.build_spec(["fdc.nal.usda.gov", "hebbarskitchen.com"], name=A.STAGING_NAME))
    assert v1 != A.agent_version(A.build_spec(["fdc.nal.usda.gov"]))
    assert v1 != A.agent_version(spec, A.kb_documents({"portion_standards": {"_default": {"serving": 200}}}))
    assert set(A.job_input("x", None, "IN")) == {"dish", "portion", "region_key"}


class StubTools:
    def __init__(self, accept_on=2):
        self.calls, self.trace, self.submissions, self.accepted, self.accept_on = [], [], [], None, accept_on

    def call(self, name, args, call_id):
        self.calls.append(name)
        if name == "submit_food_record":
            self.submissions.append({"kind": "derived", "accepted": len(self.submissions) + 1 >= self.accept_on})
            if self.submissions[-1]["accepted"]:
                self.accepted = type("V", (), {"kind": "derived", "food_id": 7, "product_id": None})()
        return {"toolCallId": call_id, "output": "{}"}


class ScriptAgent:
    def __init__(self, rounds):
        self.rounds, self.submitted = list(rounds), []

    def _ev(self):
        if not self.rounds:
            return iter([{"type": "text-delta", "delta": "done"}])
        names = self.rounds.pop(0)
        return iter([{"type": "text-delta", "delta": "x"}, {"type": "data-function-call-request", "data": {
            "requestId": "r", "calls": [{"toolCallId": f"c{i}", "name": n, "arguments": "{}"} for i, n in enumerate(names)]}}])

    def stream_turn(self, sid, text):
        self.first = json.loads(text)
        return self._ev()

    def submit_tool_results(self, sid, rid, results):
        self.submitted.append([r["toolCallId"] for r in results])
        return self._ev()


def test_harness_answers_every_call_and_stops_at_round_limit():
    a = ScriptAgent([["lookup_indb", "lookup_usda"], ["submit_food_record"], ["submit_food_record"]])
    t = StubTools(accept_on=2)
    out = run_research(a, "s", {"dish": "d", "portion": None, "region_key": None}, t)
    assert out["outcome"] == "accepted" and out["rounds"] == 3 and a.submitted[0] == ["c0", "c1"]
    a2 = ScriptAgent([["lookup_indb"]] * 20)
    out2 = run_research(a2, "s", {"dish": "d", "portion": None, "region_key": None}, StubTools(), max_rounds=4)
    assert out2["ended"] == "round_limit" and out2["outcome"] == "no_record" and len(a2.submitted) == 4
    a3 = ScriptAgent([])
    run_research(a3, "s", {"dish": "d", "portion": None, "region_key": None}, StubTools(), resume=True)
    assert a3.first["continue"] is True


def test_managed_agents_adapter_uses_documented_sdk_shape():
    class Stream:
        def __init__(self, evs): self.evs = evs
        def __enter__(self): return iter(self.evs)
        def __exit__(self, *a): return False

    class Session:
        id = "sess-9"
        def __init__(self):
            self.turns = type("T", (), {"stream": lambda _s, input: Stream([{"type": "text-delta", "delta": input}])})()
        def submit_tool_results(self, request_id, results):
            return Stream([{"type": "finish", "rid": request_id, "n": len(results)}])

    class Sessions:
        def create(self): return Session()
        def get(self, sid): return Session()

    class SDK:
        def __init__(self): self.agents = type("A", (), {"get": lambda _s, aid: type("Ag", (), {"sessions": Sessions()})()})()
        def request(self, m, p, **kw): return {"m": m, "p": p}
    c = ManagedAgentsClient("agent-1", sdk=SDK())
    sid = c.start_session()
    assert sid == "sess-9"
    assert list(c.stream_turn(sid, "hello")) == [{"type": "text-delta", "delta": "hello"}]
    assert list(c.submit_tool_results(sid, "r1", [{}, {}])) == [{"type": "finish", "rid": "r1", "n": 2}]
    c2 = ManagedAgentsClient("agent-1", sdk=SDK())
    assert c2.reattach("sess-9") is None                 # no pending-request accessor → harness starts a new turn
    assert c.request("POST", "/v2/agents") == {"m": "POST", "p": "/v2/agents"}


def _fetcher(routes, host_ok=lambda h: True, **kw):
    seen = []

    def h(req):
        seen.append(str(req.url))
        return routes(req)
    f = PageFetcher(client=httpx.Client(transport=httpx.MockTransport(h), follow_redirects=False), host_ok=host_ok, **kw)
    return f, seen


def test_page_fetcher_https_only_and_size_cap():
    f, _ = _fetcher(lambda r: httpx.Response(200, text="<p>Energy 95 kcal</p>" + "x" * 5000), max_bytes=200)
    assert f.text("http://chaipoint.com/a") == (None, "")
    dom, text = f.text("https://chaipoint.com/a")
    assert dom == "chaipoint.com" and text.startswith("Energy 95 kcal") and len(text) <= 200


def test_page_fetcher_checks_every_redirect_hop_before_requesting_it():
    allow = lambda d: d in ("chaipoint.com", "cdn.chaipoint.com")
    def routes(r):
        return {"/a": httpx.Response(302, headers={"location": "https://cdn.chaipoint.com/b"}),
                "/b": httpx.Response(200, text="Energy 95 kcal"),
                "/evil": httpx.Response(302, headers={"location": "https://169.254.169.254/latest/meta-data"}),
                "/off": httpx.Response(302, headers={"location": "https://untrusted.example/x"}),
                "/down": httpx.Response(301, headers={"location": "http://chaipoint.com/b"}),
                "/loop": httpx.Response(302, headers={"location": "/loop"})}[r.url.path]
    f, seen = _fetcher(routes)
    assert f.text("https://chaipoint.com/a", allow=allow) == ("cdn.chaipoint.com", "Energy 95 kcal")
    for path in ("/evil", "/off", "/down"):
        seen.clear()
        assert f.text(f"https://chaipoint.com{path}", allow=allow) == (None, "")
        assert seen == [f"https://chaipoint.com{path}"]                    # refused target never requested
    assert f.text("https://chaipoint.com/loop", allow=allow) == (None, "")
    assert f.text("https://untrusted.example/x", allow=allow) == (None, "")
    priv, seen = _fetcher(routes, host_ok=lambda h: h != "chaipoint.com")   # host resolving to a private IP
    assert priv.text("https://chaipoint.com/a", allow=allow) == (None, "") and seen == []
    assert f.text("https://chaipoint.com:8443/a", allow=allow) == (None, "")
