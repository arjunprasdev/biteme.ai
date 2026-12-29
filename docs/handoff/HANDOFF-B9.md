# HANDOFF-B9

## Summary (≤10 lines)
B9 hardens the backend, again as an **overlay** on B8 (the v1 repo was not available). New migration **012**.
- **Rate limits** per user on AI routes (Postgres fixed windows): assistant, AI actions, menu scan, voice session, voice turn → 429 `rate_limited` + `Retry-After`; WS close 4429; `voice.error rate_limited`.
- **Breakers verified on every provider**: found and fixed four gaps — embeddings, Managed Agents, Saaras STT and Bulbul TTS were not behind their breakers. Added stream/WebSocket guards and `__cause__`-aware failure classification.
- **Structured JSON logs** with `request_id`, `task_id`, `step_id`, `tool`; **`ai_usage`** rows record tokens/units per task, step, tool and user. Cost stays NULL because prices are unverified.
- **Nightly eval job** records *every* suite in `eval_runs`, including skips and errors, and acts as a gate. Fixed an eval bug that made the gate pass whenever **any** case passed.
- **Retention** jobs; **privacy guard** at the hosted-agent boundary; complete **README** and **`.env.example`**; end-to-end **smoke script**.
- Ran: **307 tests passed** (twice), smoke **19/19** on a freshly created database, reco golden **60/60**, voice golden **40/40**, migrations 001→012 twice. All provider calls were **offline fakes** — no live Sarvam/Supabase call was made.

## Files added / changed (path — purpose)
New
- `supabase/migrations/012_ops_hardening.sql` — `rate_limit_counters`, `ai_usage`, retention indexes (service-only tables, RLS on).
- `backend/app/core/obs.py` — trace context (`scope`, `bind`), `JsonFormatter`, `configure_logging`, `RequestContextMiddleware` (pure ASGI).
- `backend/app/core/ratelimit.py` — buckets, `RateLimiter`, `enforce`, `check_decision`, `AI_ACTIONS`.
- `backend/app/core/usage.py` — `record`, `as_user`, pricing/cost, `UsageSink` (async batch writer), metering proxies, `meter_services`, `summary`.
- `backend/app/services/retention.py` — `run`, `maybe_run` (throttled), `python -m app.services.retention`.
- `backend/evals/nightly.py` — nightly job + gate.
- `backend/scripts/smoke_e2e.py` — fresh-project end-to-end smoke; `backend/scripts/usage_report.py` — per-tool report.
- `backend/data/pricing_v1.json` — price table (all NULL, `verified:false`).
- `backend/README.md`, `backend/.env.example` (complete; replaces `.env.example.b0-additions`, now deleted), `backend/requirements-b9.txt`, `backend/ops/nightly-evals.yml` (CI template, not executed).
- Tests: `tests/test_b9_offline.py` (36), `tests/test_b9_ops.py` (10, DB/HTTP/WS).
- `docs/handoff/B9-smoke.generated.json` — report of the smoke run listed below.

Changed
- `app/providers/resilience.py` — `guarded_iter`, `async_guard`, `CircuitBreaker.record`, cause-chain classification, `breaker.open/closed` log events, trace context copied into the provider pool.
- `app/providers/sarvam_embeddings.py` (now `guarded` + metered), `sarvam_managed_agents.py` (session create + event streams behind the breaker), `sarvam_stt.py` (connect behind the breaker), `sarvam_tts.py` (connect+stream behind the breaker; error frames → `ProviderError`).
- `app/tasks/runner.py` — task/step trace scopes, usage user scope, `task.run`/`step.finished`/`step.failed`/`task.ended` events.
- `app/assistant/tools.py` — tool pool keeps the trace context and adds `tool=<action>`.
- `app/api/v3/actions.py`, `assistant.py`, `voice.py`; `app/voice/session.py` — rate limits + usage/trace scopes.
- `app/api/v3/runtime.py` — `_ops_services` (privacy guard → metering → sink → limiter), metered chat/Decisions, request-id middleware, sink drained on stop.
- `app/api/v3/standalone.py` (`/health` adds usage-sink counters; optional log setup), `app/workers/task_worker.py` (JSON logs, sink drained).
- `app/services/outbox/dispatcher.py` — retention step (`stats.retention`).
- `app/services/personal/home_picks.py` — marks precompute sessions `input.origin='home_picks'`.
- `app/services/research/guard.py` — `PrivacyGuardedAgent`, `PrivacyViolation`, `outbound_problems`.
- `evals/reco_rules.py`, `evals/voice.py` — return `passed` as a boolean (bug fix, see Decision 7); voice eval disables per-user limits.
- `scripts/verify_migrations.py` — expects the 012 tables and indexes.
- `docs/CONTRACTS.md` (§4.1 `voice.error`, §4.5 note, §7.3, §7.4, §7.5, new **§13**), `docs/BUILD-PHASES.md`.

## Public interfaces (merged into CONTRACTS.md §13)
- HTTP: every response carries `X-Request-Id`. AI routes can return **429** `{error:{code:'rate_limited', message, retryable:true, details:{bucket, limit, window_s, retry_after_s}}}` + `Retry-After`.
- WS: close **4429** (session rate limited); `voice.error {code:'rate_limited', retry_after_s}` (utterance dropped).
- Task error code `privacy_violation` (research task; not retried).
- `GET /health` (standalone): `{ok, providers:{name:{state, failures}}, usage_sink:{written, dropped}|null}`.
- Dispatch stats: `retention: {conversation_state, abandoned_tasks, task_events, picks_sessions, rate_limit_windows, usage_rows, ms} | null`.
- Python: `obs.scope/bind/unbind/event/configure_logging/RequestContextMiddleware`; `ratelimit.RateLimiter/enforce/check_decision/AI_ACTIONS`; `usage.record/as_user/metered/meter_services/UsageSink/summary/price_cost`; `resilience.guarded_iter/async_guard`; `retention.run/maybe_run`; `guard.PrivacyGuardedAgent`; `evals.nightly.run/main`.
- CLIs: `python -m evals.nightly`, `python -m scripts.smoke_e2e`, `python -m scripts.usage_report`, `python -m app.services.retention`.
- No new actions, task kinds, cards or user-facing routes.

## API summary for the frontend phases (F1–F7)
Source of truth: `docs/CONTRACTS.md` (§4 wire contracts, §7 runtime, §8 assistant, §9 menu, §11 voice, §12 personal, §13 ops); Python mirror `app/domain/contracts.py`. Frontend types must match those definitions.

**Auth & headers.** Supabase JWT (v1 dependency at merge) on REST; voice WS uses `?access_token=<jwt>`. Writes send `Idempotency-Key` (≤200 chars; reuse it on retries). Optional: `X-Action-Channel: ui|voice|assistant`, `X-Confirm: true` (confirm_write only), `X-Request-Id` (echoed; useful in bug reports), `Prefer: respond-async`.

| Area | Endpoint | Use in UI |
|---|---|---|
| Actions | `GET /api/actions` · `POST /api/actions/{name}` · `POST /api/actions/{action_id}/undo` | Every button. Response `{name, risk, action_id, result, undo, replayed}`; show the `undo` card for 10 s on reversible writes; `409 needs_confirmation` → confirm dialog → repeat with `X-Confirm: true` |
| Tasks | `GET /api/tasks/active` · `GET /api/tasks/{id}` · `GET /api/tasks/{id}/events` (SSE, `Last-Event-ID`) · `POST …/resume {input}` · `POST …/cancel` | Progress only from real events; resume cards from `/active`; reconnect SSE with Last-Event-ID |
| Assistant | `POST /api/assistant/turn {text, conversation_id?, language?, stream?}` | SSE: `task.started → ack → tool.* / card / ui.navigate → text.delta → task.finished` or `waiting_user{card: confirm}` |
| Voice | `WS /api/voice/stream` (+ `GET /api/voice/acks/{clip_id}`) | `start` → `voice.ready`; PCM s16le 16 kHz binary frames; `text`/`confirm`/`barge_in`/`end_of_speech`; `caption.*`, `tts.start` + binary audio + `tts.end`, `voice.trace`, `voice.error` |
| Personal | `PUT /api/me/location` · `GET/PUT/DELETE /api/memory[/{id}]` · `GET /api/home-picks?slot=` | Consent & location UI; memory screen (reject inferred patterns); Home picks (`fresh`/`stale`/`missing` + `task_id`) |
| Menu | actions `start_menu_review` → task parks `waiting_user` with `menu_items_review` → `verify_menu` → `recommend_meals {context:'restaurant'}` | Per-page provisional cards; low-confidence fields highlighted |

**Cards** (`card` discriminator): `reco_list`, `reco_item` (combo, `is_anchor`, `reasons`, `source_chip`), `menu_items_review`, `day_summary`, `log_draft`, `followup`, `source_chip` (show the label and sources, keep attribution visible), `undo`, `confirm`. Every nutrient value carries `provenance` and sources; `status: provisional` values can be replaced by `value.upgraded`.

**Errors to handle.** `{error:{code, message, details?}}`: 400/404/409/422 action errors (§7.3), **429 `rate_limited`** (show "please wait", retry after `Retry-After` s; never retry in a tight loop), 401 → re-auth, 501 `not_implemented` (`delete_account_data`). WS: 4401 re-auth, 4429 back off, 4503 retry later.

## DB changes (migrations applied, new columns used)
- **012_ops_hardening.sql**: tables `rate_limit_counters(user_id, bucket, window_secs, window_start, count)` and `ai_usage(... task_id, task_kind, step_no, step_name, tool, provider, model, operation, input_tokens, output_tokens, units, unit, latency_ms, ok, cost, currency)`; indexes `rate_limit_counters_window`, `ai_usage_created`, `ai_usage_task`, `ai_task_events_created`, `conversation_state_expires`. Idempotent.
- Now written: `reco_sessions.input.origin = 'home_picks'` for precompute sessions; `ai_tasks.status='cancelled'` for abandoned `waiting_user` tasks (retention); `eval_runs` rows for skipped/errored suites and `suite='nightly'`.
- Migrations 001→012 verified twice on a fresh database (plain Postgres 16 + pgvector + Supabase shim).

## Env vars added
`BITEME_RATE_LIMIT_ENABLED` (1), `BITEME_RL_ASSISTANT|AI_ACTION|MENU_SCAN|VOICE_SESSION|VOICE_TURN` (defaults in code), `BITEME_LOG_FORMAT` (json), `BITEME_LOG_LEVEL` (INFO), `BITEME_LOG_CONFIGURE` (0), `BITEME_USAGE_METERING` (1), `BITEME_PRICING_FILE`, `BITEME_RETENTION_ENABLED` (1), `BITEME_RETENTION_INTERVAL_MINUTES` (60), `BITEME_RETENTION_BATCH` (5000), `BITEME_RETENTION_MAX_BATCHES` (20), `BITEME_RETAIN_CONVERSATION_GRACE_HOURS` (1), `BITEME_RETAIN_TASK_EVENTS_DAYS` (7), `BITEME_RETAIN_PICKS_SESSIONS_DAYS` (14), `BITEME_RETAIN_USAGE_DAYS` (90), `BITEME_EVAL_DSN`, `BITEME_EVAL_SUITES`, `BITEME_EVAL_GATE` (reco_rules,voice), `BITEME_EVAL_AGENT_ID`, `BITEME_EVAL_AGENT_VERSION`, `BITEME_SMOKE_LOG`. `.env.example` now lists every variable the code reads, and a test enforces it.

## Decisions made + reason
1. **Rate limits in Postgres, not memory or Redis.** Architecture v3.1 puts rate limits in Postgres cache tables at MVP stage and Redis at scale. Per-process counters would not hold across API instances, and one upsert per AI request is cheap. **Fails open** on DB errors because availability matters more than limiter strictness. Denied attempts count too.
2. **Only AI work is limited**: assistant turns, the eight model/resolver read actions, menu scans, voice connects and utterances. Undo, writes, memory and navigation are never throttled, so a user can always undo or delete.
3. **Usage is metered by proxies around services, not inside each provider**, so it covers real Sarvam clients and offline fakes. Embeddings are the exception because they have no service slot and are metered inside the provider. Telemetry is **async and lossy by design**: it never blocks or fails a request.
4. **Cost is NULL until prices are verified.** I did not verify Sarvam's current price list, so `pricing_v1.json` ships with NULL prices and `verified:false`. Tokens and units are always stored, and cost can be back-filled from them.
5. **Tool attribution**: assistant tool/action name → step name → voice stage. Model calls in an orchestrator step are attributed to that step (`model_1`…), and calls inside an action to the action.
6. **No user ids in logs.** `task_id` is the join key; `ai_usage.user_id` (FK, cascade) supports per-user cost without putting identifiers into log streams.
7. **Eval gate bug fixed (it blocked this phase).** `evals.reco_rules.run` / `evals.voice.run` returned `{"passed": bool, **metrics}`, where `metrics["passed"]` is the case count. That overwrote the boolean, so the CLI exit code was green whenever ≥1 case passed. The boolean now wins and the count is in `passed_cases`.
8. **Every eval suite is recorded, including skips.** A suite missing prerequisites (no INDB data, no staging agent) gets a `passed=false` row with `status:'skipped'` and the reason. Dashboards therefore cannot mistake a missing suite for a pass. The default gate is only the suites that can always run offline (`reco_rules`, `voice`).
9. **Nightly evals are a CLI plus a cron template, not an in-process job.** The voice suite commits a test user and demo catalog, so it must run against staging. The job refuses the production `DATABASE_URL` when `BITEME_ENV=production`.
10. **Retention is conservative.** Ordinary recommendation history is never purged. Only precompute sessions explicitly marked `origin='home_picks'` and referenced by nothing are removed. `interaction_log` is kept (only its link to an expired conversation is cleared). Events of live tasks are kept.
11. **Privacy guard at the provider boundary** adds defence in depth to B6's job check. Tool results are checked for UUIDs, e-mails and tokens, but not for phone-like digit runs (nutrient lists can contain long digit runs); the job text gets the full check.
12. **`obs.scope` is class-based.** A generator-based scope left open by a `BaseException` (the B6 crash test) reset itself at garbage collection and leaked task ids into later code on that thread. A regression test covers it.
13. **Smoke uses the real app on a real socket** (uvicorn in-process) with the background worker and dispatcher threads. This tests production code paths, while still letting the script inject offline fakes and read what was sent to the agent.

## Deviations from ARCHITECTURE-v3.1 (and why)
- "Traces per task" are JSON log lines plus `ai_usage`/`ai_task_events`; no tracing backend (OTel) was added. Shipping lines to a log store is a deployment choice.
- "Latency SLO dashboards" are not built. The data exists (`voice.trace`, `ai_usage.latency_ms`, `step.finished.ms`), but no dashboard was built.
- Cost per tool exists as a schema, but values are NULL until prices are filled in (Decision 4).
- `delete_account_data` remains **501**. CONTRACTS §7.3 earmarked it for B9, but PHASE-B9 does not scope it, and deleting `auth.users` needs v1's Supabase Admin API path (see Open issues).

## Tests: what ran, results (honest); what could not run
Environment: Python 3.12.16, PostgreSQL 16.2 + pgvector 0.6.2 (pgserver), Supabase shim, FastAPI 0.168.4, uvicorn 0.58.0, websockets 17.4.
- `python -m pytest -q tests` (BITEME_TEST_DSN + shim) → **307 passed**, run twice after the last code change (261 from B8, all still green, + 36 `test_b9_offline` + 10 `test_b9_ops`). pytest-randomly is not installed here, so no random-order run.
- **Flake found and fixed:** one run of the B9 subset failed once in 13 runs (output not captured). The most likely cause is a minute boundary falling between rate-limited requests, which resets the fixed-window count. The limiter clock is now pinned mid-window in `test_b9_ops.py` and in the smoke script. After the fix, 10 + 5 repeated runs of the subset had 0 failures. The cause is inferred, not proven.
- `python -m pytest -q spikes/test_offline.py` → **7 passed**.
- `python -m scripts.verify_migrations --dsn <fresh> --with-shim --v1-dir tests/db/v1_baseline` → **OK** (001→012 applied twice).
- `python -m evals.reco_rules --no-record` → **60/60**, exit 0 (p50 26.2 ms, p95 73.8 ms). `python -m evals.voice --no-record` → **40/40**, intent/language/localized 1.0, audio 40/40, exit 0 (**offline fakes**).
- `python -m evals.nightly --dsn <migrated empty DB>` → exit 0; rows: reco_rules ✓, voice ✓, nutrition_accuracy **skipped** (0 INDB recipes), resolve_coverage **skipped** (same), nutrition_accuracy_agent **skipped** (no staging agent/key), nightly ✓ (gate reco_rules,voice).
- **Smoke** `python -m scripts.smoke_e2e --admin-dsn … --with-shim --v1-dir tests/db/v1_baseline` → **19/19 PASSED** on a newly created database (then dropped); report in `docs/handoff/B9-smoke.generated.json`. Highlights: warm Home picks `served_ms` 4.18; rate limit codes `[200, 429, 429]` with `Retry-After: 30` (pinned clock); research job keys only `dish, portion, region_key`, no user id/e-mail/name/coordinates/memory/utterance in any of the payloads sent to the agent, guard violations 0; retention removed the planted expired conversation, old events and old usage row; usage rows attributed to `research` and `voice.tts`; 21 `step.finished` log lines all carry `task_id`/`step_id`; no user id/e-mail in 86 log lines; nightly gate green.
- B9 acceptance tests in `test_b9_ops.py`:
  - Per-user 429 with isolation between users and counters in the DB.
  - AI actions are limited, but `get_day` is not.
  - Voice limits close a session with 4429 and reject a turn with `voice.error`.
  - The env kill-switch works.
  - An assistant turn writes 2 `ai_usage` rows with tokens, step and tool, and JSON logs carry `step_id`.
  - The full retention policy works, including keep cases.
  - Dispatch throttling works.
  - Picks sessions are marked for retention.
  - Nightly evals record ran/skipped/error suites.
  - `reco_rules` returns a boolean.
- **Not run:**
  - Any **live Sarvam** call: chat token counts in production, STT/TTS breakers against real sockets, Managed Agents SDK surface.
  - **Supabase itself**: smoke on a real fresh Supabase project/branch, RLS under real JWTs, and the `--dsn` path of the smoke script.
  - Browser clients.
  - **Load tests**: limiter contention, sink throughput.
  - The **CI template** `ops/nightly-evals.yml`.
  - The **v1 merge**.
  - The smoke used the debug-user header (`BITEME_ENV=test`), not JWT auth.

## Open issues / TODO for later phases
- **Fill `data/pricing_v1.json`** from Sarvam's price list or invoice, then set `verified:true`. Until then `cost` is NULL.
- **Run the smoke on a fresh Supabase branch** (`--dsn`, v1 migrations from `supabase/migrations`) and with `--live` + `SARVAM_API_KEY` (+ `BITEME_RESEARCH_AGENT_ID` for the research/privacy step). Record the results.
- **Live breaker check**: confirm real STT/TTS/Managed Agents exception types trip the breaker as intended. `_FAIL_NAMES` and the cause chain cover common httpx/websockets/SDK names; the SDK's own types are unverified.
- **Load data for the data-dependent evals** (B2 data run on staging) so `nutrition_accuracy` / `resolve_coverage` run instead of skip. Then add them to `BITEME_EVAL_GATE` once thresholds are agreed.
- **`delete_account_data`** still returns 501. Implement at merge with v1's auth-user deletion: cascade covers our tables, including `ai_usage` and `rate_limit_counters`.
- **`interaction_log` retention** is not defined (voice traces grow per turn). Decide a window with product/privacy.
- **Rate-limit tuning**: the defaults are guesses, not measured. Revisit with real traffic. Consider Redis at scale (architecture §scale).
- **MERGE:**
  - Call `obs.configure_logging()` in v1 `main.py`, or keep v1's logging and add `obs.ContextFilter` to its handler.
  - `install_v3` adds the request-id middleware to the v1 app.
  - Wire `current_user_id` and `services["ws_auth"]` to v1 auth.
  - Check for v1 tables that reference `reco_sessions` beyond those retention already checks (meal_logs, reminders, menu_scans, meal_log_items→reco_items, home_picks_cache).
- Carry-overs from B8 still open: live IP geolocation, festival dates, synthetic-catalog realism, v1 habit builder / Food DNA feedback mapping.

## How to run / verify this phase
```bash
cd backend
pip install -r requirements-b2.txt -r requirements-b3.txt -r requirements-b9.txt
export BITEME_TEST_DSN=postgresql://…/throwaway BITEME_TEST_SHIM=1
python -m pytest -q tests                                              # 307 expected
python -m pytest -q tests/test_b9_offline.py tests/test_b9_ops.py      # B9 only (46)
python -m scripts.verify_migrations --dsn "$FRESH_DB" --with-shim --v1-dir tests/db/v1_baseline
python -m evals.nightly --dsn "$BITEME_TEST_DSN"                       # every suite → eval_runs; exit = gate
python -m scripts.smoke_e2e --admin-dsn postgresql://postgres@localhost/postgres --with-shim \
    --v1-dir tests/db/v1_baseline --report smoke.json                  # 19/19 expected (offline fakes)
python -m scripts.usage_report --dsn "$DATABASE_URL" --hours 24        # per-tool usage
# live (not run in B9): SARVAM_API_KEY=… python -m scripts.smoke_e2e --dsn "$EMPTY_SUPABASE_BRANCH" --live
```
