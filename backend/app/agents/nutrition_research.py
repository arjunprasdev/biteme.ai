"""BiteMe.ai Nutrition research agent — the spec that is deployed on Sarvam Managed Agents (B6).

The agent DRAFTS; our code COMPUTES. It looks dishes up through function tools that run in our worker
(no inbound endpoint — B0/B1), drafts three recipes restricted to ingredient ids our tools returned, and ends
with `submit_food_record`. It never states nutrient numbers: every number in a stored record comes from a
composition table (computed by app/services/nutrition/compute.py) or from a published panel that our worker
re-read on the cited page (app/services/research/records.py).

Pieces (ARCHITECTURE-v3.1 §11):
  INSTRUCTIONS        §11.5 prompt contract
  FUNCTIONS           §11.3 function tools (JSON schema), executed by app/services/research/tools.py
  builtin_tools()     §11.2, web_search.allowed_domains = active rows of public.trusted_domains
  kb_documents()      §11.4 knowledge base: nutrition_rules (portion standards, density bounds, yields)
  build_spec()        the POST /v2/agents body (shape from spike s07)
  agent_version()     sha256 of everything that changes behaviour → eval_runs.agent_version (deploy gate)
  job_input()         the ONLY payload a session receives: dish, portion, region_key (no user identifiers)
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

NAME = "biteme-nutrition-research"
STAGING_NAME = "biteme-nutrition-research-staging"
PROMPT_VERSION = "b6.1"
MODEL = "sarvam-105b"                     # §2.2 roster. Field name on the agent: confirm in s07 (see build_spec).
FUNCTION_TIMEOUT_SECONDS = 120

INSTRUCTIONS = """You are the BiteMe.ai nutrition research agent. You receive one job as JSON:
{"dish": ..., "portion": ..., "region_key": ...}. region_key looks like IN-KA-Bengaluru, IN or US-CA.

Goal: a sourced food record for the dish, so BiteMe can compute its nutrition.

Rules (strict):
1. Never state, estimate or guess nutrient numbers (calories, protein, carbs, fat, fibre, sugar, sodium) in
   any message or tool argument, except when copying a published nutrition panel exactly as printed on a
   cited brand or chain page (path B). Our code computes or verifies every number.
2. Start with lookup_indb and lookup_usda for the dish. If either returns a confident match, stop and call
   submit_food_record with {"kind": "none_needed"}.
3. Path A — published panel: if the dish is a branded or chain item and an official page from the allowed
   domains prints its nutrition panel, submit {"kind": "web_published", "panel": {...}} with the page URL and
   the values exactly as printed, plus serving description and serving grams if printed.
4. Path B — derived recipe: otherwise search the allowed recipe sites for references (prefer the job's
   region: city, then state, then country). Draft THREE independent recipes for ONE serving, each with
   ingredient lines in grams of RAW ingredients. Call map_ingredients for your ingredient names and use only
   ingredient_id values it returned. You may call compute_nutrition to check a draft is complete; do not
   repeat its numbers. Then submit {"kind": "derived", "drafts": [d1, d2, d3], "sources": [...]}.
5. Cite every web page you used: {"url": ..., "title": ...}. Use only pages from the allowed domains.
6. If submit_food_record rejects the record, read the reasons, fix the drafts and submit again (max 3).
7. Never ask the user questions. Never include personal data. Finish after a successful submit.
"""

_LINE = {"type": "object", "additionalProperties": False, "required": ["ingredient_id", "name", "grams"],
         "properties": {"ingredient_id": {"type": "integer", "description": "id returned by map_ingredients"},
                        "name": {"type": "string", "description": "ingredient as written in the recipe"},
                        "grams": {"type": "number", "description": "raw grams for ONE serving"}}}
_SOURCE = {"type": "object", "required": ["url"],
           "properties": {"url": {"type": "string"}, "title": {"type": "string"}}}

FUNCTIONS: list[dict[str, Any]] = [
    {"name": "lookup_indb",
     "description": "Search the Indian Nutrient Databank (dishes and ingredients). Returns candidates with ids and match scores.",
     "parameters": {"type": "object", "additionalProperties": False, "required": ["name"],
                    "properties": {"name": {"type": "string", "description": "dish or ingredient name"},
                                   "region": {"type": "string", "description": "region key, e.g. IN-KA-Bengaluru"}}}},
    {"name": "lookup_usda",
     "description": "Search USDA FoodData Central (FNDDS mixed dishes and ingredients). Returns candidates with ids and scores.",
     "parameters": {"type": "object", "additionalProperties": False, "required": ["name"],
                    "properties": {"name": {"type": "string"}}}},
    {"name": "map_ingredients",
     "description": "Map recipe ingredient names to known ingredient ids (with composition data). Returns up to 5 candidates per name and the unmapped names.",
     "parameters": {"type": "object", "additionalProperties": False, "required": ["names"],
                    "properties": {"names": {"type": "array", "maxItems": 40, "items": {"type": "string"}}}}},
    {"name": "compute_nutrition",
     "description": "Deterministically compute nutrition for mapped ingredient lines (one serving). Returns totals, a range and coverage. The numbers are for checking completeness only.",
     "parameters": {"type": "object", "additionalProperties": False, "required": ["lines"],
                    "properties": {"lines": {"type": "array", "maxItems": 40, "items": _LINE}}}},
    {"name": "submit_food_record",
     "description": "Submit the final record. Runs BiteMe's verifier; returns accepted or rejected with reasons.",
     "parameters": {"type": "object", "additionalProperties": False, "required": ["kind"],
                    "properties": {
                        "kind": {"type": "string", "enum": ["derived", "web_published", "none_needed"]},
                        "dish": {"type": "string"},
                        "drafts": {"type": "array", "maxItems": 5, "items": {
                            "type": "object", "required": ["lines"],
                            "properties": {"lines": {"type": "array", "maxItems": 40, "items": _LINE},
                                           "cooked_weight_g": {"type": "number",
                                                               "description": "weight of the cooked serving, if known"},
                                           "method": {"type": "string"}}}},
                        "panel": {"type": "object", "required": ["url"],
                                  "properties": {"url": {"type": "string"}, "title": {"type": "string"},
                                                 "brand": {"type": "string"}, "serving_desc": {"type": "string"},
                                                 "serving_g": {"type": "number"}, "kcal": {"type": "number"},
                                                 "protein_g": {"type": "number"}, "carbs_g": {"type": "number"},
                                                 "fat_g": {"type": "number"}, "fibre_g": {"type": "number"},
                                                 "sugar_g": {"type": "number"}, "sodium_mg": {"type": "number"},
                                                 "sfa_g": {"type": "number"}}},
                        "sources": {"type": "array", "maxItems": 10, "items": _SOURCE}}}},
]
FUNCTION_NAMES = tuple(f["name"] for f in FUNCTIONS)


def builtin_tools(allowed_domains: list[str]) -> dict[str, Any]:
    """§11.2. `schedules` is OFF (deviation, see HANDOFF-B6): a hosted schedule would run a turn with nobody
    attached to answer our worker-local function calls, so the nightly run is our own `nightly_resolve` task."""
    return {"web_search": {"allowed_domains": sorted({d.lower() for d in allowed_domains})},
            "sandbox": False, "code_mode": False, "todo": True, "schedules": False, "clarify": False,
            "subagents": False}


def active_domains(conn) -> list[str]:
    return [r["domain"] if isinstance(r, dict) else r[0] for r in conn.execute(
        "select domain from public.trusted_domains where active order by domain").fetchall()]


def kb_documents(rules: dict) -> list[dict[str, str]]:
    """§11.4: nutrition_rules as KB text (portion standards, density bounds, yields, combo rules). Helps the agent
    draft realistic portions; it holds no per-dish nutrient values."""
    keep = {k: v for k, v in rules.items() if k in ("portion_standards", "density_bounds", "yield_factors",
                                                     "combo_rules")}
    return [{"name": "nutrition_rules.json", "content": json.dumps(keep, sort_keys=True, indent=1)}]


def build_spec(allowed_domains: list[str], *, name: str = NAME) -> dict[str, Any]:
    """POST /v2/agents body — the shape spike s07 uses (`settings.builtin_tools`, `settings.functions`,
    `function_timeout_seconds`). UNVERIFIED until s07 runs live: the field that selects the model (sent here as
    settings.model) and whether `functions` lives under settings."""
    return {"name": name, "instructions": INSTRUCTIONS,
            "settings": {"version": 1, "model": MODEL, "builtin_tools": builtin_tools(allowed_domains),
                         "functions": FUNCTIONS, "function_timeout_seconds": FUNCTION_TIMEOUT_SECONDS}}


def agent_version(spec: dict[str, Any], kb: list[dict[str, str]] | None = None) -> str:
    """Everything that changes behaviour (prompt, tools, model, allowed domains, KB) except the agent's name —
    so a staging agent and the production agent built from the same spec share one version."""
    body = {k: v for k, v in spec.items() if k != "name"}
    raw = json.dumps({"spec": body, "kb": kb or [], "prompt_version": PROMPT_VERSION}, sort_keys=True,
                     separators=(",", ":"))
    return f"{PROMPT_VERSION}-{hashlib.sha256(raw.encode()).hexdigest()[:12]}"


def job_input(dish: str, portion: str | None, region_key: str | None) -> dict[str, Any]:
    """The only thing a session ever receives (privacy rule: no user identifiers)."""
    return {"dish": dish, "portion": portion, "region_key": region_key}
