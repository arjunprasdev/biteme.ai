"""B6 test helpers: a SYNTHETIC ingredient composition fixture, a scripted fake Managed Agent that drives our real
worker-local tools through function-call requests, and a fake page fetcher.

Composition numbers below are rounded illustrative values for tests only (source 'indb' so the precedence code
path is exercised) — never production data."""
from __future__ import annotations

import itertools
import json
import threading

import psycopg

from app.services.nutrition.text import norm

# name, aliases, diet flags, per 100 g (kcal, protein, carbs, fat, fibre, sodium_mg)
INGREDIENTS = [
    ("Refined wheat flour (maida)", ["maida", "refined flour", "all purpose flour"], ["veg", "vegan"], (348, 11, 74, 0.9, 2.7, 2)),
    ("Sunflower oil", ["oil", "cooking oil", "refined oil"], ["veg", "vegan"], (900, 0, 0, 100, 0, 0)),
    ("Onion", ["onions"], ["veg", "vegan"], (40, 1.1, 9, 0.1, 1.7, 4)),
    ("Tomato", ["tomatoes"], ["veg", "vegan"], (20, 0.9, 3.9, 0.2, 1.2, 5)),
    ("Cabbage", [], ["veg", "vegan"], (25, 1.3, 5.8, 0.1, 2.5, 18)),
    ("Green chilli", ["green chili", "chilli"], ["veg", "vegan"], (40, 2, 9, 0.2, 1.5, 7)),
    ("Curry leaves", ["curry leaf"], ["veg", "vegan"], (108, 6, 18, 1, 6.4, 0)),
    ("Salt", ["table salt"], ["veg", "vegan"], (0, 0, 0, 0, 0, 38758)),
    ("Egg", ["eggs", "hen egg"], ["egg"], (143, 12.6, 0.7, 9.5, 0, 142)),
    ("Paneer", ["cottage cheese"], ["veg"], (265, 18.3, 1.2, 20.8, 0, 18)),
    ("Rice, raw", ["rice", "raw rice"], ["veg", "vegan"], (360, 7, 79, 0.6, 1.3, 5)),
    ("Mushroom, button", ["mushroom", "mushrooms", "button mushroom"], ["veg", "vegan"], (22, 3.1, 3.3, 0.3, 1, 5)),
    ("Black pepper", ["pepper", "pepper powder"], ["veg", "vegan"], (251, 10, 64, 3.3, 25, 20)),
    ("Garlic", [], ["veg", "vegan"], (149, 6.4, 33, 0.5, 2.1, 17)),
]


def seed_ingredients(conn) -> dict[str, int]:
    first = lambda row: row["id"] if isinstance(row, dict) else row[0]
    src = first(conn.execute("select id from public.nutrient_sources where code = 'indb'").fetchone())
    ids = {}
    for i, (name, aliases, diet, (k, p, c, f, fi, na)) in enumerate(INGREDIENTS):
        iid = conn.execute(
            """insert into public.ingredients (canonical_name, name_norm, aliases, diet_flags) values (%s, %s, %s, %s)
               on conflict (name_norm) do update set aliases = excluded.aliases, diet_flags = excluded.diet_flags
               returning id""", (name, norm(name), [norm(a) for a in aliases], diet)).fetchone()
        iid = first(iid)
        conn.execute(
            """insert into public.ingredient_nutrients (ingredient_id, source_id, source_code, per_100g)
               values (%s, %s, %s, %s) on conflict (ingredient_id, source_id) do update set per_100g = excluded.per_100g""",
            (iid, src, f"TEST{i:03d}", json.dumps({"kcal": k, "protein_g": p, "carbs_g": c, "fat_g": f, "fibre_g": fi,
                                                   "sugar_g": None, "sodium_mg": na, "sfa_g": None})))
        ids[norm(name)] = iid
    return ids


def seed_committed(dsn: str) -> None:
    from scripts.seed_trusted_domains import seed
    with psycopg.connect(dsn) as c:
        seed_ingredients(c)
        seed(c)
        c.commit()


B6_DISHES = ("veg kothu parotta", "paneer kothu parotta", "mushroom pepper fry",
             "chai point masala chai", "chai point ginger chai")
B6_NIGHTLY_KEYS = ("nightly:2026-12-29",)


def cleanup(dsn: str) -> None:
    """Removes only rows created for the B6 test dishes (and the fixed nightly test day), so a shared test DB
    keeps other suites' data."""
    d = list(B6_DISHES)
    with psycopg.connect(dsn) as c:
        c.execute("""delete from public.nutrition_resolutions
                     where lower(trim(query ->> 'dish')) = any(%s)""", (d,))
        c.execute("delete from public.research_submissions where dish_norm = any(%s)", (d,))
        c.execute("""delete from public.ai_tasks where user_id is null and
                       ((kind = 'resolve_dish' and input ->> 'dish_norm' = any(%s))
                        or (kind = 'nightly_resolve' and idempotency_key = any(%s)))""", (d, list(B6_NIGHTLY_KEYS)))
        # unfinished system research tasks (e.g. nightly picked another suite's estimate): never another suite's
        c.execute("delete from public.ai_tasks where user_id is null and kind = 'resolve_dish' "
                  "and status in ('queued', 'running')")
        c.execute("delete from public.foods where (source = 'derived' and name_norm = any(%s)) "
                  "or source_code like 'B6TEST%%'", (d,))
        c.execute("delete from public.products where name_norm = any(%s)", (d,))
        c.execute("""delete from public.nutrient_sources s where s.kind = 'web_page'
                     and not exists (select 1 from public.foods f where f.source_id = s.id)
                     and not exists (select 1 from public.products p where p.source_id = s.id)""")
        c.execute("delete from public.eval_runs where suite = 'nutrition_accuracy_agent'")
        c.commit()


# ---------------------------------------------------------------- recipes the fake agent "drafts"
KOTHU = {"drafts": [
    {"lines": [("maida", 110), ("oil", 12), ("onion", 60), ("tomato", 50), ("cabbage", 40), ("green chilli", 5),
               ("curry leaves", 2), ("salt", 2)], "cooked_weight_g": 240},
    {"lines": [("refined flour", 120), ("cooking oil", 15), ("onions", 55), ("tomatoes", 45), ("cabbage", 50),
               ("green chilli", 4), ("curry leaf", 2), ("salt", 2)], "cooked_weight_g": 250},
    {"lines": [("maida", 130), ("oil", 18), ("onion", 65), ("tomato", 55), ("green chilli", 6), ("salt", 2),
               ("garlic", 5)], "cooked_weight_g": 260}],
    "sources": [{"url": "https://www.archanaskitchen.com/kothu-parotta-recipe", "title": "Kothu Parotta Recipe"},
                {"url": "https://www.example-blog.com/kothu", "title": "Untrusted blog"}]}
MUSHROOM = {"drafts": [
    {"lines": [("mushroom", 200), ("onion", 50), ("oil", 10), ("pepper", 3), ("garlic", 5), ("salt", 2)], "cooked_weight_g": 220},
    {"lines": [("button mushroom", 180), ("onions", 60), ("oil", 12), ("pepper powder", 4), ("garlic", 6), ("salt", 2)], "cooked_weight_g": 210},
    {"lines": [("mushrooms", 210), ("onion", 45), ("oil", 9), ("black pepper", 3), ("curry leaves", 2), ("salt", 2)], "cooked_weight_g": 230}],
    "sources": [{"url": "https://hebbarskitchen.com/mushroom-pepper-fry", "title": "Mushroom pepper fry"}]}
NO_PANEER = {"drafts": KOTHU["drafts"], "sources": KOTHU["sources"]}      # used for "paneer kothu parotta"


class Crash(BaseException):
    """Escapes every `except Exception` — the worker process dies mid-step."""


class FakeResearchAgent:
    """Scripted Managed Agent. Per session a small state machine that only talks through function calls:
       lookup_indb + lookup_usda → (none_needed | panel | map_ingredients → compute_nutrition → submit derived)
    plans: dish_norm → {"drafts": [...], "sources": [...], "panel": {...}?, "leak": bool}
    Records every turn input (privacy assertions), sessions, submissions. `crash_on` = phase name to crash once."""

    agent_version = "test-agent-v1"

    def __init__(self, plans: dict, crash_on: str | None = None, chatter: str = "This dish has about 999 kcal."):
        self.plans, self.crash_on, self.chatter = plans, crash_on, chatter
        self.sessions: dict[str, dict] = {}
        self.turn_inputs: list[str] = []
        self.submitted: list[dict] = []
        self.ids = itertools.count(1)
        self.lock = threading.Lock()

    def start_session(self) -> str:
        with self.lock:
            sid = f"sess-{next(self.ids)}"
            self.sessions[sid] = {"phase": "start"}
            return sid

    def reattach(self, session_id: str):
        return None

    def _req(self, sid, calls):
        rid = f"req-{next(self.ids)}"
        self.sessions[sid]["req"] = rid
        return iter([{"type": "text-delta", "delta": self.chatter},
                     {"type": "data-function-call-request",
                      "data": {"requestId": rid, "calls": [{"toolCallId": f"{rid}-{i}", "name": n, "arguments": json.dumps(a)}
                                                           for i, (n, a) in enumerate(calls)]}}])

    def _done(self, text="Done."):
        return iter([{"type": "text-delta", "delta": text}, {"type": "finish"}])

    def stream_turn(self, session_id: str, text: str):
        self.turn_inputs.append(text)
        st = self.sessions.setdefault(session_id, {})
        job = json.loads(text)
        st.update(job=job, phase="lookup", submits=0)
        plan = self.plans.get(norm(job["dish"]), {})
        calls = [("lookup_indb", {"name": job["dish"], **({"region": job["region_key"]} if job.get("region_key") else {})}),
                 ("lookup_usda", {"name": job["dish"]})]
        if plan.get("leak"):
            calls.append(("lookup_indb", {"name": "owner is someone@example.com"}))
        return self._req(session_id, calls)

    def submit_tool_results(self, session_id: str, request_id: str, results: list[dict]):
        st = self.sessions[session_id]
        assert request_id == st["req"], "results must answer the pending request"
        if self.crash_on == st["phase"]:
            self.crash_on = None
            raise Crash(st["phase"])
        outs = [json.loads(r["output"]) for r in results]
        job = st["job"]
        plan = self.plans.get(norm(job["dish"]), {})
        if st["phase"] == "lookup":
            if any(o.get("confident_match") for o in outs):
                st["phase"] = "submit"
                return self._req(session_id, [("submit_food_record", {"kind": "none_needed"})])
            if plan.get("panel"):
                st["phase"] = "submit"
                return self._req(session_id, [("submit_food_record", {"kind": "web_published", "panel": plan["panel"]})])
            names = sorted({n for d in plan.get("drafts", []) for n, _ in d["lines"]})
            st["phase"] = "map"
            return self._req(session_id, [("map_ingredients", {"names": names})])
        if st["phase"] == "map":
            mapped = outs[0]["mapped"]
            st["drafts"] = [{"lines": [{"ingredient_id": mapped[n][0]["ingredient_id"], "name": n, "grams": g}
                                       for n, g in d["lines"] if n in mapped],
                             "cooked_weight_g": d.get("cooked_weight_g")} for d in plan["drafts"]]
            st["phase"] = "compute"
            return self._req(session_id, [("compute_nutrition", {"lines": st["drafts"][0]["lines"]})])
        if st["phase"] == "compute":
            st["phase"] = "submit"
            return self._req(session_id, [("submit_food_record", {"kind": "derived", "dish": job["dish"],
                                                                   "drafts": st["drafts"], "sources": plan["sources"]})])
        if st["phase"] == "submit":
            out = outs[0]
            self.submitted.append(out)
            st["submits"] += 1
            if out.get("accepted") or st["submits"] >= plan.get("max_submits", 2) or "drafts" not in st:
                return self._done()
            return self._req(session_id, [("submit_food_record", {"kind": "derived", "dish": job["dish"],
                                                                   "drafts": st["drafts"], "sources": plan["sources"]})])
        return self._done()


class FakeFetcher:
    def __init__(self, pages: dict[str, str]):
        self.pages, self.calls = pages, []

    def text(self, url, allow=None):
        self.calls.append(url)
        from app.providers.web_fetch import domain_of
        d = domain_of(url)
        if allow is not None and d and not allow(d):
            return (None, "")
        return (d, self.pages.get(url, ""))
