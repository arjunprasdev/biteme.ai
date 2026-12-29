# HANDOFF-B6

## Summary (≤10 lines)
B6 adds the background **Nutrition research agent on Sarvam Managed Agents**, again as an overlay on B5 (the v1 repo was not available here).
- An unknown dish still gets a labelled **provisional estimate immediately**; if the agent is configured, one shared, system-owned `resolve_dish` task per dish is started (or joined) and the caller's task is registered as a **watcher**.
- The worker streams the agent turn and answers its **function calls in-process** (`lookup_indb`, `lookup_usda`, `map_ingredients`, `compute_nutrition`, `submit_food_record`). No inbound endpoint, no agent token. The job sent to the agent is only `{dish, portion, region_key}`; identifier-like tool arguments are refused.
- **The agent drafts, code decides:** a *derived* record needs 3 drafts → majority ingredients, median grams → numbers computed from INDB/USDA composition; a *web_published* panel is accepted only if our worker re-fetches the page and finds each value next to its own label. All submissions are audited (migration **011**).
- On acceptance the provisional resolution is upgraded **in place** (same `resolution_id`) and `value.upgraded` goes to the research task and every watcher task.
- Nightly top-N research per region (own task), staging → eval gate → promote deploy script, trusted-domain seed.
- Tests: **206 passed** (187 earlier + 19 B6). **No live Managed Agents call was made** (no key; the s07 spike result folder was empty) — the SDK adapter is tested only against a scripted fake.

## Files added / changed (path — purpose)
New
- `supabase/migrations/011_research_agent.sql` — `resolution_watchers`, `research_submissions`, index on `nutrition_resolutions.upgrade_task_id`; RLS.
- `backend/app/agents/nutrition_research.py` — instructions, 5 function-tool schemas, builtin tools, KB documents, spec + version hash, job payload.
- `backend/app/providers/sarvam_managed_agents.py` — `ResearchAgent` protocol, `ManagedAgentsClient` (SDK adapter), `default_research_agent()`.
- `backend/app/providers/web_fetch.py` — `PageFetcher` (https only, per-hop allow-list + public-IP check, no auto redirects, size cap), `page_text`, `domain_of`.
- `backend/app/services/research/guard.py` — identifier guard; job keys allow-list.
- `backend/app/services/research/tools.py` — `ResearchTools` (the 5 function tools, dry-run + hold-out support).
- `backend/app/services/research/harness.py` — `run_research` (stream → answer every call → submit → continue; round limit).
- `backend/app/services/research/records.py` — verification + persistence of derived recipes and published panels; audit log.
- `backend/app/services/research/upgrade.py` — research task start/join + cool-down, watcher registration, `publish` (upgrade fan-out), resolver hook.
- `backend/app/services/research/nightly.py` — top-N provisional dishes per active region; once-per-UTC-day start.
- `backend/app/tasks/resolve_dish.py` — task kinds `resolve_dish` (`check → research → publish`) and `nightly_resolve`.
- `backend/data/rules/research_checks_v1.json` — verifier thresholds and dish-word → key-ingredient map.
- `backend/data/trusted_domains_v1.json`, `backend/scripts/seed_trusted_domains.py` — allow-list seed (idempotent).
- `backend/scripts/deploy_research_agent.py` — staging apply, exact-version eval gate, promote.
- Tests: `backend/tests/test_b6_research.py` (10), `backend/tests/test_b6_offline.py` (9), `backend/tests/b6_support.py`.

Changed
- `app/services/nutrition/resolver.py` — `on_provisional` hook, `compute()`, `persist()`, `Resolution.upgrade`; derived-recipe source attribution.
- `app/actions/registry.py`, `app/actions/executor.py`, `app/actions/handlers/common.py`, `app/actions/handlers/misc.py` — `ActionContext.task_id`; resolver built with the hook; `upgrade` returned next to provisional nutrition.
- `app/tasks/log_draft.py`, `app/tasks/menu_review.py` — pass the task id so drafts and menu matches watch upgrades.
- `app/db/repos/tasks.py` (`get_visible`), `app/api/v3/tasks.py` — users may read shared research tasks; resume/cancel stay owner-only.
- `app/db/repos/food_graph.py` — ingredient search helpers for `map_ingredients`.
- `app/api/v3/runtime.py` — builds `research_agent` and `page_fetcher` services.
- `app/services/outbox/dispatcher.py`, `app/api/v3/internal.py`, `app/workers/task_worker.py` — dispatch cycle receives services and starts the day's `nightly_resolve` task.
- `app/providers/resilience.py` — `web_fetch` policy (10 s / 5 / 60 s).
- `app/domain/vocab.py` — `ResearchKind`, `ResearchOutcome` + DB check mapping.
- `evals/nutrition_accuracy.py` — agent mode (`evaluate_agent`, `thresholds`).
- `scripts/verify_migrations.py` — expects the two B6 tables.
- `docs/CONTRACTS.md` (§6.1, §7.1, §7.2, §7.4, §7.5 + new **§10**), `docs/BUILD-PHASES.md`, `backend/.env.example.b0-additions` (B6 block).

## Public interfaces (merged into CONTRACTS.md §10)
- Agent spec API, `FUNCTION_NAMES`, `agent_version`, `job_input` (§10.1).
- Task kinds `resolve_dish`, `nightly_resolve`: steps, outputs, results, cool-down (§10.2).
- Resolver hook + `Resolution.upgrade = {task_id, events_url, status:'researching'}` in action results (§10.3, §6.1).
- `ResearchTools`, `run_research`, guard functions, `submit_food_record` reply shape (§10.4).
- Verification rules and the exact reason codes (§10.5).
- `ResearchAgent` protocol, `PageFetcher`, services `research_agent`, `page_fetcher` (§10.6).
- Event `value.upgraded {resolution_id, nutrition}` (already in §4.1) is now emitted.
- Shared read access to system `resolve_dish` tasks via `GET /api/tasks/{id}` and `/events` (§7.2).

## DB changes
- **New migration `011_research_agent.sql`** (idempotent). Applied 001→011 twice on a fresh DB with `scripts.verify_migrations --with-shim --v1-dir tests/db/v1_baseline` → OK.
- Now written: `nutrition_resolutions.upgrade_task_id`; `foods` rows with `source='derived'`, `recipes`(origin `derived`) + `recipe_lines`; `products` rows from verified panels; `nutrient_sources` rows of kind `web_page`; `eval_runs` suite `nutrition_accuracy_agent`; `trusted_domains` (seed).

## Env vars added
`BITEME_RESEARCH_AGENT_ID` (unset = research off), `BITEME_RESEARCH_AGENT_VERSION`, `BITEME_RESEARCH_MAX_ROUNDS` (12), `BITEME_RESEARCH_RETRY_HOURS` (24), `BITEME_RESEARCH_NIGHTLY` (1), `BITEME_RESEARCH_NIGHTLY_HOUR` (21 UTC), `BITEME_RESEARCH_NIGHTLY_TOP_N` (20), `BITEME_AGENT_EVAL_ACCEPT` (0.7), `BITEME_AGENT_EVAL_KCAL100_MAPE` (0.30), `BITEME_AGENT_EVAL_MACRO_MAE` (0.08), `BITEME_AGENT_EVAL_OVERLAP` (0.4). Uses existing `SARVAM_API_KEY`.

## Decisions made + reason
1. **One research task per dish, system-owned (`user_id NULL`), shared by every user.** Research is global knowledge with no personal data; ten users asking about the same dish start one agent session, not ten. Users follow their own task stream (watchers) or read the shared task.
2. **Watchers table instead of scanning open cards.** Each provisional value records which task showed it, so `value.upgraded` reaches exactly those streams once (`notified_at`).
3. **No new resolver rungs.** A verified panel is stored as a `products` row and a derived recipe as `foods` + active recipe, so the existing ladder finds them with the correct provenance (`web_published` / `derived`). One computation path for everything.
4. **The agent never supplies a stored number.** Derived numbers are computed from composition tables; panel numbers are stored only after our worker reads them on the cited page next to the matching label. Recipe-publisher sites are ingredient references only.
5. **Session id saved before streaming; crash → same session.** A retried `research` step reuses the stored session (`reattach`, or a new turn with `{"continue": true}`). Tool writes commit with the step checkpoint, so a crash rolls back half-done records.
6. **Cool-down after a failed attempt** (24 h) so a dish the agent cannot resolve does not start a session on every request.
7. **Deploy gate keyed to a content hash** of spec + KB: an eval result cannot be reused for a changed prompt, tool list or allow-list.
8. **Panel fetching is SSRF-safe by construction:** redirects are followed manually and every hop must pass https/443, the trusted-domain list and a public-IP check *before* it is requested.
9. **Verifier rules unchanged by tests.** The synthetic kothu parotta fixture first failed the `bread_flat` density bound (~215 kcal/100 g vs min 220); the fixture's cooked weights were made realistic (240–260 g) rather than loosening the rule. See Open issues.

## Deviations from ARCHITECTURE-v3.1 (and why)
- §11.2 / §11.4 **`schedules: false`; nightly precompute is our own `nightly_resolve` task.** A hosted schedule would run turns with no worker attached to answer the worker-local function calls (C11), so they could never finish.
- §3.4 ladder order: `web_published` panels are found at the **product** rung, which is before the dish rung, whereas §3.4 places web_published after USDA dishes. In practice research only runs for dishes that had no dish/product match, so they do not compete; revisit if panels are ever ingested for dishes INDB already has.
- §3.4 "range + confidence from 3-draft spread": the draft spread sets the stored **confidence** (and rejects with `drafts_disagree` above CV 0.35), but the shown **range** comes from the existing recipe computation, not from the draft spread.
- §3.6 accuracy harness: agent mode holds out **INDB dishes only**; FNDDS hold-outs are not included yet.
- §11.1 `sarvam.agents.apply(spec)`: the deploy script uses generic REST calls through the client because `apply` / update / KB-upload shapes are unverified (see Open issues).

## Tests: what ran, results (honest); what could not run
Environment as B5 (Python 3.12.16, PostgreSQL 16.2 + pgvector 0.6.2, Supabase shim).
- `pytest backend/tests` → **206 passed** (187 earlier + 19 B6); same result with `-p no:randomly`. B6 suites re-run twice more → 19 passed each time.
- `python -m scripts.verify_migrations --with-shim --v1-dir tests/db/v1_baseline` on a fresh DB → OK (001→011 twice).
- `pytest backend/spikes/test_offline.py` → 7 passed.
- Acceptance (`test_b6_research.py`, scripted fake agent, real DB, HTTP via TestClient):
  - **Unknown dish → provisional < 1 s, upgraded later with cited sources:** "Veg kothu parotta" returns `estimate`/`provisional` with `upgrade.events_url`; the agent is not called on the request path; after the worker runs, the stream has one `value.upgraded` with provenance `derived`, status `final`, the trusted recipe URL and INDB cited; the untrusted blog was dropped; model text containing "999 kcal" is stored nowhere. Asking again returns the same `resolution_id`, now final.
  - **Reference ingredients match the numbers:** `explain_dish` lists the merged ingredients (garlic from 1/3 drafts dropped, cabbage from 2/3 kept) with the stored grams, and recomputing them gives the shown kcal/macros within 0.05.
  - **Watchers + sharing:** a log draft and a second user's request join one research task and one session; the draft's own stream gets `value.upgraded`; another user cannot read the draft (404).
  - **Rejected record:** "Paneer kothu parotta" drafts without paneer → `missing_key_ingredient:paneer`, logged twice (agent retried), value stays provisional, cool-down prevents a new task.
  - **Crash:** a worker crash mid-research leaves `external_ref = sess-1`; the retry reuses that session (no second session) and finishes with one accepted submission.
  - Also: identifier-like tool arguments refused before execution; web panel accepted when every value is on the page and rejected when kcal is not; dish that became resolvable skips the agent; no agent configured → no task; nightly task idempotent per UTC day and ranks by demand; deploy gate refuses promotion without a passing eval for the exact version, and dry-run eval writes nothing.
- Offline (`test_b6_offline.py`): guard, draft merge, diet/name checks, label-anchored panel matching (swapped values and saturated-vs-total fat rejected), spec/version hash, harness round limit, SDK adapter shape, page fetcher (https only, size cap, every redirect hop checked before request, private-IP host refused, non-443 port refused).
- **Not run:** any real Managed Agents call (no key; spike s07 not run). Unverified: SDK import path and method names, how a session is re-attached, the tool-result submission method and shape, whether a new turn is accepted while a function call is pending, the agent model field, function-tool placement in the spec, update/PATCH and KB-upload endpoints, and real `web_search` behaviour with `allowed_domains`. No real web page was fetched. No v1 integration.

## Open issues / TODO for later phases
- **Run s07 with a key** and align `ManagedAgentsClient` + `scripts/deploy_research_agent.py` with the real SDK/REST shapes; then run `evals/nutrition_accuracy.py --agent` on staging before the first promote.
- **Licence/ToS of every trusted domain is unverified** (notes per row in `trusted_domains_v1.json`); confirm before production, and check that listed chains actually publish nutrition pages.
- **Density bound vs mixed dishes:** `parotta` → `bread_flat` (220–400 kcal/100 g), but stir-fried kothu/chilli parotta with vegetables can fall a little below 220 in reality. Consider a separate classification for kothu/chilli parotta (B2 rules) after nutritionist review; the verifier itself should stay strict.
- Panel matching handles row-oriented text ("Protein 2.8 g"); column-oriented tables are rejected (safe failure, value stays provisional). Consider a structured table parser if many chain pages are column-based.
- `PageFetcher`: DNS can change between our IP check and the connection (rebinding). Acceptable for a fixed allow-list of public sites; pin the resolved IP if the list ever becomes user-editable.
- Agent-mode eval uses INDB hold-outs only; add FNDDS hold-outs (§3.6).
- Frontend F2: subscribe to `upgrade.events_url` or the card's task stream, replace the value in place on `value.upgraded`, and switch the source chip.
- v1 merge items from HANDOFF-B3/B5 still apply.

## How to run / verify this phase
```bash
cd backend
export BITEME_TEST_DSN=postgresql://…/throwaway BITEME_TEST_SHIM=1
python -m pytest -q tests                                   # 206 expected
python -m pytest -q tests/test_b6_research.py tests/test_b6_offline.py
python -m scripts.verify_migrations --dsn "$FRESH_DB" --with-shim --v1-dir tests/db/v1_baseline
python -m scripts.seed_trusted_domains --dsn "$DATABASE_URL"                       # allow-list
# live (after s07 confirms the SDK/REST shapes):
#   SARVAM_API_KEY=… python -m scripts.deploy_research_agent --dsn "$DATABASE_URL" --stage   # prints staging agent id + version
#   SARVAM_API_KEY=… python -m evals.nutrition_accuracy --dsn "$DATABASE_URL" --agent \
#        --agent-id <staging id> --agent-version <version> -n 30                             # records the gate result
#   SARVAM_API_KEY=… python -m scripts.deploy_research_agent --dsn "$DATABASE_URL" --promote # refused unless that version passed
#   then set BITEME_RESEARCH_AGENT_ID / _VERSION, ask for an unknown dish and follow upgrade.events_url
```
