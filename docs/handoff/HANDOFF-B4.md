# HANDOFF-B4

## Summary (≤10 lines)
B4 adds the live harness and rule-correct recommendations, again as an **overlay on B3** (the v1/v2 application repo was not available in this workspace).
- **Recommendations v3**: template-based combo composer, anchor arranger (named dish → same-family variants → Best→Better→Good), location priors from `region_key`, `context_fit` stub; persisted to `reco_sessions`/`reco_items`.
- **Verifier**: R1 combo, R2 ordering, R3 diet/allergen (re-checked per component), R4 plausibility flags, R5 provenance; sarvam-105b structured critic only on soft flags (cannot drop the anchor or add numbers).
- **B4 actions** recommend_meals, make_it_fit, compare, what_if, explain_dish implemented; `menu_review.rank` now uses ranking v3; `Prefer: respond-async` gives a progressive SSE envelope (`home_reco`/`menu_rank` tasks).
- **Tools** over the Action Registry, **router** (heuristics → Decisions API opt-in → orchestrator), **orchestrator loop** as a durable `assistant_turn` task (≤6 model steps, parallel tools, checkpoint per step, compaction, trace), `POST /api/assistant/turn` SSE.
- **Golden suite** `evals/reco_rules.py`: **60/60 on the synthetic demo catalog**, recorded in `eval_runs`. Full test suite: **171 passed** (PostgreSQL 16.2).
- **No live Sarvam call was made** (no API key here): chat, Decisions and critic are tested against fakes / mocked HTTP only.

## Files added / changed (path — purpose)
New
- `backend/app/services/reco/{context,constraints,combine,scoring,engine,verifier,service,critic}.py` — context (goal, intake, slot budget, region), hard filters, nutrition combine, scoring/tiers, composer + anchor arranger, verifier R1–R5, service (verify → persist → cards; menu ranker), 105B critic.
- `backend/app/actions/handlers/reco.py` — the five B4 actions.
- `backend/app/tasks/recommend.py` — `home_reco` / `menu_rank` tasks (progressive events).
- `backend/app/tasks/assistant_turn.py` — `assistant_turn` TaskDef (step list, resume key `confirmed`).
- `backend/app/assistant/{tools,router,orchestrator,prompts}.py` — Tool protocol + ActionTool + catalogue, router, loop steps, prompt/templates.
- `backend/app/providers/sarvam_chat.py` — Chat Completions v2 client (streaming, tool-call fragment assembly, `reasoning_effort: null` on sarvam-105b) + `ChatModel` protocol.
- `backend/app/providers/sarvam_decisions.py` — Decisions API client (`/v2/systemone`, request shape from spike s02).
- `backend/app/api/v3/assistant.py` — `POST /api/assistant/turn`.
- `backend/evals/reco_rules.py` (60-prompt golden suite) · `backend/evals/catalog_fixture.py` (SYNTHETIC catalog, `source='demo'`, never for production).
- Tests: `backend/tests/test_b4_{router,reco,assistant,offline}.py`, `backend/tests/b4_support.py`.

Changed
- `app/tasks/runner.py` — `StepContext.emit_live()` (own autocommit connection, adds `step_no`); early stop `STOP="__stop__"` in a step output ends the step list (also on re-run).
- `app/tasks/menu_review.py` — default `menu_ranker` = ranking v3.
- `app/actions/registry.py` / `executor.py` / `api/v3/actions.py` — `prefer_async` (`Prefer: respond-async`) plumbed into `ActionContext`.
- `app/actions/handlers/misc.py` — the five B4 `deferred(...)` registrations removed.
- `app/services/nutrition/resolver.py` — `resolve_food(row)` (resolve a catalog row without a second name search; same published-value/recipe logic).
- `app/services/reco/constraints.py` — more gluten words + **family-level allergen exclusion** (found by the golden suite: veg ramen, penne and phulka passed a gluten allergy).
- `app/domain/contracts.py` — `ConfirmCard` (`card='confirm'`) added to the `Card` union.
- `app/providers/resilience.py` — `sarvam_router` policy (1 s, 3 failures, 30 s).
- `app/api/v3/tasks.py` — SSE generator extracted as `event_stream()` (reused by the assistant route); `X-Task-Id` header.
- `app/api/v3/runtime.py` — imports reco handlers + new task kinds; builds `chat`, `router`, `reco_critic` services; mounts the assistant router.
- `tests/test_b3_actions.py`, `tests/test_b3_api.py` — the "deferred → 501" checks now use `recall` (B8) because the B4 actions are implemented.
- `docs/CONTRACTS.md` (§4.1, §4.2, §7.1, §7.3, §7.5 + new **§8**), `docs/BUILD-PHASES.md` (B4 status), `.env.example.b0-additions` (B4 block).

## Public interfaces (merged into CONTRACTS.md §8)
- Route `POST /api/assistant/turn` (body/headers/SSE order/result in §8.3); task kind `assistant_turn` (resume input `{"confirmed": true}`).
- Card `confirm {task_id, action, prompt, args}`; `card` events may be `provisional: true` (no ids); `text.delta` and live events carry `step_no`; `ui.navigate` also on assistant SSE.
- Tools: `Tool`, `ToolContext`, `ToolResult`, `ActionTool`, `tool_names()`, `get_tool()`, `openai_tools()` (§8.1). Router `Router.route(text, working) -> Route` (§8.2).
- Actions recommend_meals, make_it_fit, compare, what_if, explain_dish (args/results §8.4); tasks `home_reco`, `menu_rank`.
- `verify(...) -> Verdict`, `make_critic(chat)` (§8.5); `ChatModel.complete(...) -> ChatResult` (`app/providers/sarvam_chat.py`).
- Runner: `StepContext.emit_live`, `runner.STOP` (§7.1).

## DB changes
**None.** Uses existing 006–008 tables/columns: `ai_tasks*`, `conversation_state` (`working`, `summary`), `interaction_log`, `user_memory`, `reco_sessions.envelope`, `reco_items.{components, is_anchor, nutrition_range, sources}`, `foods.{family, role, diet, region_states}`, `meal_templates`, `user_locations`, `eval_runs`.

## Env vars added
`BITEME_ROUTER_MODE` (heuristics), `BITEME_ROUTER_MODEL` (clef), `BITEME_TURN_MODEL` (sarvam-105b-conversations), `BITEME_PLAN_MODEL` (sarvam-105b), `BITEME_RECO_CRITIC` (1), `BITEME_TURN_BUDGET_SECONDS` (25), `BITEME_COMPACT_CHARS` (12000). Existing `SARVAM_API_KEY` / `SARVAM_API_BASE` are reused.

## Decisions made + reason
1. **Tools = actions.** `ActionTool` calls `ActionExecutor.execute(channel='assistant')`; nothing is re-implemented, so UI, voice and assistant share risk policy, idempotency, action_log and undo.
2. **One step per model iteration's tool batch** (`tools_i`), not one step per tool call: parallel calls need separate connections, and each write is already idempotent per call (`asst:<task>:<call_id>`), so a re-run step replays writes instead of duplicating them. Model calls are separate steps and are never repeated after they succeed.
3. **Upper-bound step list + `__stop__`** instead of a dynamic runner: the B3 runner's static step list and hash chain stay unchanged; a turn that finishes early simply stops.
4. **Routing happens in the request** (heuristics ≈ ms) so the `ack` commits with the task row and is the first thing the client sees; the turn then runs immediately in a thread (`run_inline` claims only `queued`, so the in-process worker cannot double-run it).
5. **Router default = heuristics** because the B0 s02 Decisions eval is still PENDING; the "105B fallback" is the orchestrator itself (no extra classification round trip).
6. **confirm_write is never model-confirmed**: the turn parks in `waiting_user` with a `confirm` card; only `resume {"confirmed": true}` (a user action) executes it, re-running only the parked step.
7. **Live (pre-checkpoint) cards carry no ids** (`provisional: true`); ids appear only in the checkpointed list card, so a rollback can never leave the UI pointing at rows that do not exist.
8. **Degrade, don't fail**: no chat model / provider error → a helpful `degraded` reply and `succeeded` task; the fast path never needs a model.
9. **Allergen families** are excluded conservatively (e.g. all noodles for gluten) — a false "no" is acceptable for an allergy, a false "yes" is not.

## Deviations from ARCHITECTURE-v3.1 (and why)
- §2.6 "checkpoint after every tool call": implemented as one checkpoint per *batch* of parallel calls with per-call idempotency (decision 2).
- §2.2 Router "Clef if it passes the eval": wired behind `BITEME_ROUTER_MODE=decisions`, default off until s02 is run.
- `ui.navigate` is emitted on the assistant SSE as well as voice WS (text assistant can open screens too).
- `recommend_meals` stays `read` risk although it writes `reco_sessions`/`reco_items` (analytics/history rows, nothing the user must undo).

## Tests: what ran, results (honest); what could not run
Environment: Python 3.12.16, PostgreSQL 16.2 + pgvector 0.6.2 with the Supabase shim (`BITEME_TEST_SHIM=1`), FastAPI 0.136.3, pydantic 2.12.5, httpx 0.28.1.
- `pytest backend/tests` → **171 passed** (B1–B3 suites + B4: router 29, reco/verifier/golden 14, assistant end-to-end 12, offline 6). The two B3 tests that asserted "recommend_meals/compare → 501" were changed to use `recall` (still deferred to B8).
- `pytest backend/spikes/test_offline.py` → **7 passed**.
- `python -m evals.reco_rules --dsn …` → **60/60** (combo 16/16, anchor 20/20, diet 14/14, location 10/10), p50 ≈ 24 ms per recommendation; row written to `eval_runs`. First run was 57/60: one router phrase ("I'd like …") and a real gluten-allergy gap — both fixed, not test-adjusted.
- Assistant acceptance (TestClient over real DB, scripted fake model): "I want teriyaki noodles for dinner" → teriyaki card first, noodle variants next, then others, no model call; "what should I eat for dinner" → combos ordered Best→Better→Good; parallel tool calls, streamed text, trace, working memory in the next turn, confirm-then-resume (model not re-called, one action_log row), crash in a tools step → retry without re-calling the model, 6-step cap, degraded mode, idempotent POST, draft → "yes save it" → meal logged with undo card, compaction, async recommend envelope.
- **Not run:** any real Sarvam API call (chat streaming/tool calls, Decisions router accuracy/latency, structured-output critic) — no API key in this workspace; the s01/s02 spikes remain to be run. No real INDB/USDA data — the golden suite uses the synthetic catalog, so it proves rules, **not** nutrient values or how appetising the ranking is. No v1 integration and no Supabase (RLS/Auth) run.

## Open issues / TODO for later phases
- Run spikes s01/s02 with a key; confirm Sarvam's streamed `delta.tool_calls` format and parallel calls; decide `BITEME_ROUTER_MODE`.
- Ranking realism with the synthetic values is not evaluated (e.g. "Margherita pizza + salad" can rank top for a veg dinner). Re-run the golden suite and add a taste/quality review once INDB/USDA are loaded.
- Router heuristics are English-only; Indic text goes to the orchestrator (or Decisions). B5 voice should add language-aware patterns.
- Read tools re-run when a `tools_i` step is retried — `recommend_meals` then writes an extra `reco_session` (harmless, but noise in history).
- `ActionTool` timeout stops waiting but cannot cancel the DB call; writes are safe (replay by key), reads just finish late.
- `emit_live` deltas from a re-run model step repeat with the same `step_no`; the frontend (F1) must replace by `step_no`.
- Per-turn thread (`_kick`) is fine for the demo; move to the worker pool under load (P3/B9).
- `interaction_log` has no retention policy; compaction only summarises.
- Restaurant recommendations from chat need a finished menu review (`constraints.scan_id`); the orchestrator gets `menu_not_ready` otherwise (B5 wires the scan flow into voice/chat).
- v1 merge items from HANDOFF-B3 still apply (auth dependency, settings, v2 route wrappers).

## How to run / verify this phase
```bash
cd backend
export BITEME_TEST_DSN=postgresql://…/throwaway BITEME_TEST_SHIM=1   # plain Postgres + pgvector
python -m pytest -q tests                         # 171 expected
python -m evals.reco_rules --dsn "$BITEME_TEST_DSN" --verbose   # 60/60, writes eval_runs
# live (needs SARVAM_API_KEY): uvicorn --factory app.api.v3.standalone:create_app
curl -N -H 'X-Debug-User-Id: <uuid>' -H 'Content-Type: application/json' \
     -d '{"text":"I want teriyaki noodles for dinner"}' localhost:8000/api/assistant/turn   # BITEME_ENV=test
```
