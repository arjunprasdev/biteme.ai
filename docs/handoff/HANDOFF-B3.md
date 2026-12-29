# HANDOFF-B3

## Summary (≤10 lines)
B3 adds durable execution and one action layer for UI + voice, as an **overlay** (the v1/v2 application repo was not available in this workspace).
- **Task runner**: ordered checkpointed steps, idempotent start, lease + heartbeat, backoff, skip-by-input-hash, `waiting_user`, resume (whitelisted keys), cancel, optional steps → `partially_succeeded`.
- **SSE** with `Last-Event-ID` replay, `GET /api/tasks/active` resume cards, resume/cancel routes.
- **Action Registry**: all 29 contract actions registered with typed args; 18 implemented, 11 typed-but-501 with the owning phase. Idempotency, undo (atomic, once), confirmation only for irreversible deletion.
- **Menu review** is a durable `menu_review` task (one checkpoint per page → user edit step → match → rank).
- **Outbox dispatcher**: due reminders → push via outbox; habit rebuild via outbox; retry/backoff/dead; reaps crashed tasks.
- **Provider resilience**: per-provider timeout + circuit breaker.
- **All four acceptance checks pass against PostgreSQL 16, including a real SIGKILL of the API process** (see Tests). Merging into the v1 app is still to do (list below).

## Files added / changed (path — purpose)
New
- `backend/app/tasks/runner.py` — TaskDef/StepDef/StepContext, TaskRunner (start, work_once, run_forever, run_inline), resume_task, cancel_task.
- `backend/app/tasks/log_draft.py` — `log_draft` task (deterministic text parser → resolver) — draft store for `confirm_log`.
- `backend/app/tasks/menu_review.py` — `menu_review` task, `TextMenuReader` (pasted menus), reader/ranker service hooks.
- `backend/app/actions/registry.py` — `@action` / `@inverse` / `deferred`, ActionDef, ActionError family, `tool_schemas()`.
- `backend/app/actions/executor.py` — execute (idempotency, confirmation, undo payload) and undo.
- `backend/app/actions/handlers/{common,intake,followups,profile,menu,misc}.py` — handlers + inverses.
- `backend/app/services/intake_v3.py` — create/soft-delete/restore meal, day summary, habit-rebuild trigger, follow-up cancel rule.
- `backend/app/services/reminders_v3.py` — follow-up planning (120 min, quiet hours, 18 h expiry) and due-reminder → push outbox.
- `backend/app/services/outbox/dispatcher.py` — `run_dispatch_cycle`, push + habits-rebuild senders.
- `backend/app/providers/resilience.py` — `guarded`, CircuitBreaker, policies.
- `backend/app/api/v3/{deps,tasks,actions,internal,runtime,standalone,v2_bridge}.py` — routes, `install_v3(app)`, standalone app, v2 bridge helper.
- `backend/app/core/settings_v3.py`, `backend/app/db/conn_v3.py`, `backend/app/workers/task_worker.py`.
- Tests: `backend/tests/test_b3_{offline,runner,actions,api,kill_resume}.py`, `tests/b3_support.py`, `tests/b3_server.py`; `conftest.py` gained `cuser` (committed user) and `factory`.
- `backend/requirements-b3.txt`.

Changed
- `app/db/repos/action_log.py` — `+complete()` (result + undo payload + expiry set after the handler runs).
- `app/db/repos/tasks.py` — `+reap_exhausted_ids()` (so `task.failed` events can be appended).
- `app/domain/contracts.py` — `start_menu_review` args `+restaurant_name?, slot?`; `V3_ROUTES +GET /api/tasks/{task_id}, GET /api/actions`.
- `docs/CONTRACTS.md` — §4.4, §4.5, §5 updated; **new §7 Runtime [final-B3]**. `docs/BUILD-PHASES.md` B3 status. `phases/PHASE-B4.md` gained step 0 (build on B3). `.env.example.b0-additions` B3 block.

## Public interfaces — merged into CONTRACTS.md §7
Task runner API and step semantics (§7.1), SSE behaviour (§7.2), action HTTP API + error codes + implemented/deferred list (§7.3), outbox (§7.4), resilience policies (§7.5).

## DB changes
**None.** 006 already had every table/column B3 needs (`ai_tasks`, `ai_task_steps`, `ai_task_events`, `outbox`, `action_log`, `meal_logs.action_id` from 008). No migration 010.

## Env vars added
`BITEME_ENV`, `BITEME_UNDO_SECONDS` (30), `BITEME_TASK_LEASE_SECONDS` (30), `BITEME_TASK_HEARTBEAT_SECONDS` (10), `BITEME_INPROC_WORKER` (1), `BITEME_WORKER_POLL_SECONDS` (0.5), `BITEME_DISPATCH_INTERVAL_SECONDS` (15), `BITEME_SSE_POLL_SECONDS` (0.3), `BITEME_SSE_MAX_SECONDS` (120). Reused: `DATABASE_URL`, `CRON_SECRET`, `FOLLOWUP_DELAY_MIN`, `FOLLOWUP_EXPIRES_HOURS`.

## Decisions made + reason
1. **Checkpoint = one transaction** (step writes + step row + events + outbox). A crash loses only the in-flight step; no external side effect happens outside the outbox.
2. **Ownership re-check before every commit** (`locked_by` + `running` under the task row lock) — a stalled worker whose lease was taken, or a cancelled task, can never commit.
3. **Chained step hashes** — edits to an early input re-run every later step; untouched earlier steps are skipped (menu pages are not re-read after the user edits).
4. **Optional steps** (menu pages) that fail permanently are stored as `skipped` and not retried on resume; the review card marks the page `failed`; the task ends `partially_succeeded`.
5. **Risk comes from the contract**, not the handler: `@action` reads risk/args from `contracts.ACTIONS`; a test fails if handler arg names drift from §4.4.
6. **action_log first, handler second, `complete()` last** in one transaction — a handler error rolls back the log row, so retrying with the same key works; the undo window starts when the action completes.
7. **Undo is itself an action** (`undo`, default key `undo:<id>`) so a double tap replays instead of erroring; voice "undo that" = `undo {}`.
8. **Drafts are `log_draft` tasks** (`draft_id` = task id) — durable, resumable, user-scoped, expire with the task (24 h). `confirm_log` refuses a draft that is already logged (unless that log was undone).
9. **Meal items stored with `servings = 1`** and nutrition for the whole logged portion — day totals are correct whether a reader multiplies by servings or not. Every item is validated against the §4.3 Nutrition contract (provenance + sources) before insert.
10. **Server never trusts client nutrition** for follow-up answers: stored reco item nutrition is used only if it satisfies §4.3, else the dish is re-resolved.
11. **Reminders stay the schedule**; the dispatcher turns due reminders into `push` outbox rows (dedupe by reminder id) — "reminder scheduling + push through the outbox" without a second scheduler table.
12. **In-process worker by default** (matches v1's in-process scheduler); `python -m app.workers.task_worker` for a separate process.
13. **Undo of a goal change requires it to be the latest change** (409 otherwise) — avoids reactivating a goal over a newer one. Undo of dismiss/answer restores the exact previous reminder status (contract said "→ sent"; restoring the real previous status is strictly more correct for `scheduled` reminders).

## Deviations from ARCHITECTURE-v3.1 (and why)
- **v2 URLs are not yet thin wrappers** — the v2 route modules are not in this workspace, so their request/response shapes cannot be preserved safely. Delivered instead: `app/api/v3/v2_bridge.py` (`run_v2_action` + `V2_ROUTE_ACTIONS` mapping) and the merge recipe below.
- **Menu OCR adapter is a hook** (`services["menu_reader"].read_page`) — the "current OCR path" lives in v1. Pasted text works out of the box (`TextMenuReader`). Without the adapter, image pages fail as optional steps (`ocr_not_configured`) and the user can type items in the review step.
- **Ranking is a hook** (`services["menu_ranker"]`); default returns items unranked with `ranked: false`. B4 replaces it.
- `set_location`, `remember_preference`, `forget_preference`, `recall`, `my_patterns` are deferred to **B8** (which owns location + memory per BUILD-PHASES), not implemented in B3.
- `start_menu_review` gained optional `restaurant_name` and `slot` args (v1 `menu_scans` has both; the matcher uses the restaurant as `place`).

## Tests: what ran, results (honest); what could not run
Ran here (PostgreSQL 16 + pgvector via pgserver, Supabase shim, v1 baseline 001–005 + 006–009):
- `BITEME_TEST_DSN=<pg16> BITEME_TEST_SHIM=1 pytest -q backend/tests` → **110 passed** (B1 28 + B2 39 + B3 43).
- Offline (no DSN): **43 passed, 67 skipped**.
- `test_b3_kill_resume.py` + `test_b3_api.py` repeated 3× → passed every time.

Acceptance (all automated):
| Criterion | Test | Result |
|---|---|---|
| Kill the API mid menu review → restart → resume at the edit step, nothing lost | `test_kill_api_mid_menu_review_then_resume`: real uvicorn process with in-process worker, **SIGKILL** while page 3 is being read; DB shows pages 1–2 `succeeded`; restart → task reclaimed after lease → `waiting_user` with all 6 items from 3 pages; pages 1–2 **not re-read**; edits submitted → live SSE to `task.finished`; result = edited list | pass |
| Double POST with same Idempotency-Key → one log | `test_double_post_same_key_creates_one_log` (HTTP) + `test_draft_then_confirm_is_idempotent` | pass |
| Undo of log / goal works | `test_undo_log_once_and_restore_cancelled_followup`, `test_goal_change_and_undo`, `test_delete_meal_and_undo` (+ quiet hours, follow-ups) | pass |
| SSE replay | `test_menu_text_review_resume_and_sse_replay`: gap-free ids, `Last-Event-ID: 2` returns only seq > 2, `?after=` continues to `task.finished` | pass |

Could NOT run here:
- **v1 app integration** (v1 routes, auth dependency, v1 OCR path, v1 ranker, v1 meal repo, v1 habit builder, v1 Web Push sender) — repo not available.
- **Supabase** (real auth schema, RLS with real JWTs, pooler) — only the shim.
- Real Sarvam calls — B3 makes none itself.
- Load/concurrency beyond the multi-worker lease test.
- **Still pending from B2:** real INDB/USDA ingest, ≥ 90 % coverage eval, accuracy baseline.

## Open issues / TODO for later phases
**v1 merge (do first when the repo is available)**
1. `app/main.py`: `install_v3(app, build_runtime(services={...}))` with: `resolver_factory`, `menu_reader` (wrap the current OCR path), `menu_ranker` (v1 rank used by `/api/verified-menu`), `targets_for` + `validate_targets` (v1 target computation + BMR floor, G14), `push_client` (v1 VAPID sender), `habit_rebuild` (v1 habit builder), `validate_upload_path` (v1 private-bucket path rule).
2. Auth: override `app.api.v3.deps.current_user_id` with v1's Supabase JWT dependency. Keep `BITEME_ENV != test` in production (the debug header is ignored otherwise).
3. `/internal/dispatch`: replace the v1 handler body with `run_dispatch_cycle(rt.factory, rt.senders)`; set `SCHEDULER_ENABLED=0` or make the v1 scheduler call the same cycle — **do not run two dispatchers that both send push**.
4. Wrap v2 writes with `run_v2_action` (table in `v2_bridge.py`), keeping v1 response models. `POST /api/meals` needs "items → draft" first (create a `log_draft` task with the given items as its result, then `confirm_log`).
5. Align the chosen-dish key on reminders (`payload.chosen` here) with v1's field; compare `create_meal` with v1 `repos/meals.py` (reminder locking) and delegate where equal.
6. `conn_v3.connect()` opens a connection per call; point it at v1's pool. Each open SSE stream and each running task's heartbeat holds one connection — size the pool for it.

**Later phases**
- B4: implement the 5 B4 actions, `assistant_turn` tasks, real ranking (see PHASE-B4 step 0).
- B5: replace `menu_reader.read_page` with Document AI Extract inside the same task (use `ctx.set_external_ref(job_id)` before awaiting so a restart re-attaches).
- B6: register an `agent_call` outbox sender / `resolve_dish` TaskDef for the research agent.
- B7: voice gateway calls `ActionExecutor.execute(..., channel="voice")` and forwards task events on the WS.
- B8: implement location + memory actions; fill meal context columns (daypart, season, …) in `create_meal`.
- B9: `delete_account_data`; metrics on task latency/retries, outbox dead rows, breaker states (`breaker_states()`); LISTEN/NOTIFY instead of SSE polling if DB load matters.
- `draft_log` can return `status: running` if the background worker claims the task before the request does (rare); the client then follows SSE.

## How to run / verify this phase
```bash
cd backend
pip install -r requirements-b2.txt -r requirements-b3.txt pytest
# throwaway DB (plain Postgres 16 + pgvector): schema is dropped/recreated
BITEME_TEST_DSN="$THROWAWAY" BITEME_TEST_SHIM=1 pytest -q tests          # 110 tests
pytest -q tests/test_b3_kill_resume.py                                    # acceptance: real SIGKILL
# standalone API (no v1): BITEME_ENV=test lets you pass X-Debug-User-Id
DATABASE_URL=... BITEME_ENV=test CRON_SECRET=dev uvicorn --factory app.api.v3.standalone:create_app
curl -X POST localhost:8000/api/actions/draft_log -H 'X-Debug-User-Id: <uuid>' -H 'content-type: application/json' \
     -d '{"text":"2 chapati, dal and rice"}'
```
