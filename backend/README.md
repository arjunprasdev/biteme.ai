# BiteMe.ai — backend (v3.1 overlay, B1–B9)

FastAPI + psycopg 3 on Supabase Postgres (pgvector). This directory is an **overlay** on the v1 backend: it adds
the v3.1 runtime (durable AI tasks, one Action Registry for UI/voice/assistant, Sarvam providers, menu scan on
Document AI, the Nutrition research agent on Managed Agents, the voice gateway, personal/place-aware
intelligence) and B9 hardening. It has been built and tested against plain PostgreSQL 16 + pgvector with a
Supabase shim and **offline provider fakes**; it has not yet been merged into the v1 repo, run on Supabase, or
validated against live Sarvam endpoints. See `docs/handoff/HANDOFF-B9.md` for the exact status.

## Layout
```
app/api/v3/        routes (tasks + SSE, actions, assistant, voice WS, personal, internal cron, standalone app)
app/actions/       Action Registry + handlers (routes → actions → tools → services → repos/providers)
app/assistant/     router, orchestrator, typed tools
app/tasks/         durable task runner + task kinds          app/workers/   separate worker process
app/services/      nutrition, reco, menu, research, personal, outbox dispatcher, retention
app/providers/     Sarvam chat/decisions/text/STT/TTS/embeddings/Doc AI/Managed Agents, web fetch, resilience
app/core/          settings, obs (structured logs), ratelimit, usage (tokens/cost)
app/db/            connection factory + repositories          app/domain/    contracts + vocabularies
evals/             golden suites + nightly job                scripts/       data jobs, deploy, smoke, reports
data/              rules, places, pricing (prices NULL until verified)
tests/             pytest (DB tests need a throwaway Postgres)  ops/           CI templates (not executed)
../supabase/migrations/006–012   v3.1 schema (001–005 are v1)
```

## Setup
```bash
cd backend
pip install -r requirements.txt -r requirements-b2.txt -r requirements-b3.txt -r requirements-b9.txt   # v1 + overlay
cp .env.example .env            # every variable the code reads is listed (tests enforce it)
```
Minimum: `DATABASE_URL`, `CRON_SECRET`, `BITEME_ENV=development`. Without `SARVAM_API_KEY` the app still runs:
heuristic router, rules-only verifier, typed voice turns without audio, labelled estimates for unknown dishes.

## Database
```bash
# apply migrations in order: v1 001–005, then 006_v3_runtime … 012_ops_hardening (Supabase SQL editor / CLI)
# verify on a THROWAWAY database (applies everything twice and checks the schema contract):
python -m scripts.verify_migrations --dsn "$FRESH_DB" --with-shim --v1-dir tests/db/v1_baseline   # plain Postgres
python -m scripts.seed_rules --dsn "$DATABASE_URL"
python -m scripts.seed_trusted_domains --dsn "$DATABASE_URL"
# reference data (B2 data run — downloads not bundled): INDB from its public GitHub repo, USDA FDC CSVs
python -m scripts.ingest_indb_graph --dsn "$DATABASE_URL"
python -m scripts.ingest_usda --dsn "$DATABASE_URL" --dir data/fdc/foundation --dir data/fdc/sr_legacy --dir data/fdc/fndds
python -m scripts.embed_foods --dsn "$DATABASE_URL"            # needs SARVAM_API_KEY
```
INDB and USDA licence status is `pending` — keep their attribution visible.

## Run
```bash
uvicorn --factory app.api.v3.standalone:create_app        # standalone (dev/staging); /health shows breakers
# v1: in app/main.py after the v1 routers →  from app.api.v3.runtime import install_v3; install_v3(app)
# separate worker (set BITEME_INPROC_WORKER=0 on the API):
python -m app.workers.task_worker --dispatch
# cron (if the in-process dispatcher is off): POST /internal/dispatch with header x-cron-secret: $CRON_SECRET
```
`install_v3` mounts the routes, the task worker + outbox dispatcher threads (default) and the `X-Request-Id`
middleware. **MERGE (required):** override `app.api.v3.deps.current_user_id` with v1's Supabase JWT dependency
and set `services["ws_auth"]` for the voice WebSocket; `BITEME_ENV=test` (debug-user header) must never be used in
production.

## Operations (B9)
| Concern | Where | Notes |
|---|---|---|
| Rate limits | `app/core/ratelimit.py`, table `rate_limit_counters` | per user on AI routes; 429 `rate_limited` + `Retry-After`; WS 4429; `BITEME_RL_<BUCKET>` |
| Structured logs | `app/core/obs.py` | JSON lines with `request_id`, `task_id`, `step_id`, `tool`; `BITEME_LOG_FORMAT=json|text` |
| Tokens / cost | `app/core/usage.py`, table `ai_usage` | per task/step/tool/user; `python -m scripts.usage_report --hours 24`; cost NULL until `data/pricing_v1.json` is filled |
| Breakers | `app/providers/resilience.py` | every provider (sync, streams, WebSockets); state on `/health`; `breaker.open` log events |
| Retention | `app/services/retention.py` | in the dispatch cycle (hourly) or `python -m app.services.retention` |
| Privacy | `app/services/research/guard.py` | `PrivacyGuardedAgent`: nothing user-identifying reaches the hosted agent |
| Evals / gate | `evals/nightly.py` | `python -m evals.nightly --dsn $BITEME_EVAL_DSN` (staging only); template `ops/nightly-evals.yml` |

Migration for B9: `012_ops_hardening.sql`.

## Tests, evals, smoke
```bash
export BITEME_TEST_DSN=postgresql://…/throwaway BITEME_TEST_SHIM=1   # DB tests drop/recreate the public schema!
python -m pytest -q tests                                  # without BITEME_TEST_DSN only offline tests run
python -m pytest -q spikes/test_offline.py
python -m evals.reco_rules --dsn "$BITEME_TEST_DSN" --no-record      # 60 golden recommendation cases
python -m evals.voice --dsn "$BITEME_TEST_DSN" --no-record           # 40 voice cases (offline fakes; --live with a key)
python -m evals.nightly --dsn "$BITEME_EVAL_DSN"                     # all suites → eval_runs; exit 1 if the gate fails
# end-to-end on a FRESH database (creates and drops it), real HTTP/SSE/WS against uvicorn:
python -m scripts.smoke_e2e --admin-dsn postgresql://postgres@localhost/postgres --with-shim \
    --v1-dir tests/db/v1_baseline --report smoke.json
python -m scripts.smoke_e2e --dsn "$EMPTY_SUPABASE_BRANCH_DB" [--live]   # fresh project; --live = real Sarvam
```

## Frontend contract
`docs/CONTRACTS.md` is the source of truth (Python mirror `app/domain/contracts.py`); the frontend API summary is
in `docs/handoff/HANDOFF-B9.md`.
