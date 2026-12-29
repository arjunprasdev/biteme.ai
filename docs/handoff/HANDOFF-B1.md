# HANDOFF-B1

## Summary (≤10 lines)
B1 lands the v3.1 schema (006–008 + new **009** HNSW index), a single vocabulary module that equals every DB CHECK, the wire contracts (events, cards, Nutrition, Action Registry, routes) in code and in `docs/CONTRACTS.md`, and six repositories.
**Migrations 001→009 were applied twice on a real PostgreSQL 16.2 + pgvector 0.6.2** (with a small Supabase shim) — no errors, all expected tables/indexes/RLS/seed rows present, and every enum equals its live CHECK.
**28 tests pass against that database** (repos, concurrency, undo, idempotency, HNSW index use, constraint drift); 7 offline tests pass without a DB.
The B0 findings are merged into the architecture and into the B2–B7 phase prompts.
Not done: running on Supabase itself, merging into the real repo (`app.domain.models`, v1 repos, `verify_schema`), and the v1 boot/smoke check — the application repo was not available in this session.

## Files added / changed (path — purpose)
- `supabase/migrations/006_v3_runtime.sql`, `007_food_graph.sql`, `008_context_personalisation.sql` — from the v3.1 pack; 007 keeps the web-page-only URL uniqueness fix; one stale comment in 007 updated (index now lives in 009).
- `supabase/migrations/009_embedding_index.sql` — NEW: `food_embeddings_dims_match` check + partial HNSW expression index `(embedding::vector(768)) vector_cosine_ops WHERE model='embeddinggemma-2'` + `(entity_type, model)` lookup index.
- `backend/app/domain/vocab.py` — NEW: all StrEnums + `DB_CHECKS` map ((table, column) → enum).
- `backend/app/domain/contracts.py` — NEW: `EventEnvelope`, `EventType`, `Nutrition`, 8 card models (`Card` discriminated union), `ACTIONS` registry table, `V3_ROUTES`.
- `backend/app/db/repos/{tasks,outbox,action_log,memory,food_graph,context}.py` — NEW repositories.
- `backend/scripts/verify_migrations.py` — NEW: apply 001→009 twice + assert tables, indexes, CHECK = enum, RLS, seeds.
- `backend/tests/` — `conftest.py`, `sql_checks.py`, `test_vocab_constraints.py` (live), `test_vocab_sql_static.py` (offline), `test_repos.py`, `test_contracts.py`, `db/supabase_shim.sql`, `db/v1_baseline/001–005` (copies of the attached v1 files for the harness only).
- `docs/CONTRACTS.md` — finalised (§2 vocabularies, §4 wire contracts, §5 repositories); §4 tables generated from code and guarded by a test.
- `docs/ARCHITECTURE-v3.1-intelligence.md` — rev B1 (changelog C11; see Deviations).
- `phases/PHASE-B2…B9.md`, `PHASE-F1…F7.md` — shared header corrected; B2/B3/B4/B5/B6/B7 scope items corrected (see below). B0/B1 prompts left as issued.
- `docs/handoff/HANDOFF-B0.md` — "five architecture corrections" → six (it lists six).

## Public interfaces — merged into CONTRACTS.md
- Enums: `app.domain.vocab.*` (CONTRACTS §2).
- Events: 13 task events + 7 voice events; envelope `{v:1, task_id, seq, type, ts, data}`; seq gap-free per task.
- Cards: `reco_list, reco_item, menu_items_review, day_summary, log_draft, followup, source_chip, undo`.
- Nutrition object with `range`, `provenance`, `sources[]`, `confidence`, `status`, `portion`, `resolution_id`.
- Actions: 29 (CONTRACTS §4.4), incl. new `choose_dish`, `forget_preference`, `set_location`, `delete_history`, `delete_account_data`.
- Routes: CONTRACTS §4.5 — no `/internal/agent-tools/*`.
- Repositories: CONTRACTS §5.

## DB changes
- New: 009 (constraint + 2 indexes). 006–008 unchanged apart from one comment.
- Verified (plain Postgres harness): 001→009 applied twice; 33 expected tables; RLS on for all; 8 dataset sources seeded; HNSW index chosen by the planner for the exact query `FoodGraphRepo.search_embeddings` issues.
- **Not applied on Supabase yet.** Run `python -m scripts.verify_migrations --dsn <Supabase branch/local DSN>` (no `--with-shim`) before B2.

## Env vars added
None in runtime code. Tests: `BITEME_TEST_DSN` (throwaway DB — the fixture drops and recreates `public`), `BITEME_TEST_SHIM=1` for plain Postgres, optional `BITEME_TEST_V1_DIR`.

## Decisions made + reason
1. **`app.domain.vocab` is the single source of enums**; `app.domain.models` re-exports `Provenance` (and may re-export the rest). Avoids two lists drifting.
2. **Repos are synchronous psycopg 3 with an injected connection and never commit.** Matches the "psycopg 3 repositories" in the context pack; atomic action + undo + outbox writes need one caller-owned transaction. *If the real repo uses `AsyncConnection`, the port is mechanical (add `await`); SQL is unchanged.*
3. **Two drift tests**: offline (parses SQL; runs in any CI) and live (reads `pg_constraint`; also fails on any new CHECK that no enum maps; v1-only CHECKs listed explicitly).
4. **009 uses a partial expression index**, not a typed column, so other embedding models/dims can coexist. If s03 measures ≠ 768, add 010 with another partial index — never edit 009.
5. **Undo window**: UI toast 10 s (invariant); `action_log.undo_expires_at` default 30 s so a spoken "undo that" after TTS still works. B3 may lower it.
6. Task claim reclaims expired leases; a task that dies on its last attempt is set `failed` by `reap_exhausted()` (run it with the dispatcher), so it surfaces as a resume card rather than hanging in `running`.
7. A `final` nutrition resolution is never overwritten by a `provisional` one (prevents a slow estimate from clobbering an upgrade).
8. A user-rejected inferred memory fact is never re-asserted by inference.

## Deviations from ARCHITECTURE-v3.1 (and why) — now merged (rev B1, C11)
1. No `/internal/agent-tools/{tool}`; worker answers function-call requests in the agent stream (§1, §9, §11.1, §11.3).
2. Router on Decisions API `POST /v2/systemone` (Clef/Prism) (§2.2, §12).
3. `bulbul:v4-flash`; Malayalam/Odia → `bulbul:v3` (§1, §4.2, §6.1).
4. Realtime STT `/speech-to-text-realtime/ws`; tune VAD silence from 1,000 ms (§6.1).
5. One Document AI Extract job per page, `Idempotency-Key={task_id}:{page_no}` (§5.2).
6. `reasoning_effort: null` on live `sarvam-105b` calls (§4.2).
7. Migration 009 + vocab location (§13).

## Tests: what ran, results (honest); what could not run
- Ran: `python -m scripts.verify_migrations --dsn <pg16> --with-shim --v1-dir tests/db/v1_baseline` → **OK** (two full passes, 0 failures).
- Ran: `BITEME_TEST_DSN=<pg16> BITEME_TEST_SHIM=1 pytest -q backend/tests` → **28 passed**.
- Ran: `pytest -q backend/tests` without a DB → **7 passed, 21 skipped**.
- Environment: PostgreSQL 16.2 + pgvector 0.6.2 (pgserver), Python 3.12, psycopg 3.3, Pydantic 2.12.
- **Harness limits:** (a) Supabase objects (`auth.users`, `auth.uid()`, `storage.buckets`) are stubbed; (b) the harness has no `pg_trgm`, so trigram GIN indexes in 001/004/007 were applied as btree in the harness only — the migration files are unchanged; (c) Supabase runs a newer pgvector — HNSW needs ≥ 0.5, expression index behaviour should be identical but is unverified there.
- **Not run:** Supabase apply; v1 app boot + smoke flows (app repo not provided); B0 live spikes (no key) — 768 dims still documented, not measured.

## Open issues / TODO for later phases
- Merge into the real repo: add `from app.domain.vocab import Provenance  # re-export` (plus others as needed) to `app/domain/models.py` and delete its local Provenance list; add `__init__.py` to `app/db/repos/` if the package is new; align repo module names if v1 uses a `*_repo.py` suffix; extend the v1 `verify_schema` (if present) with the 006–009 tables.
- Add `psycopg[binary]>=3.1`, `pydantic>=2.6` to requirements if not already present (Python ≥ 3.11 for `StrEnum`).
- B2: confirm 768 with s03 before backfilling embeddings; seed `trusted_domains`; fill ingredient tables.
- B3: schedule `reap_exhausted()` and `purge_expired()` with the dispatcher; implement handlers for every `ACTIONS` entry.
- B0 bug found while re-running `backend/spikes/test_offline.py` (7 passed): the report-rendering test writes a **mock** `docs/handoff/B0-facts.generated.md` (row `x | y | 1 | measured`). Deleted from this pack; fix the test to write to a temp dir before anyone runs it again, or the mock could be mistaken for measured facts.
- Voice smoke list for the v1 app (run after merge): sign in → onboarding → home picks → Cook reco → log → Today totals → follow-up push → menu scan → Garden.

## How to run / verify this phase
```bash
cd backend
pip install "psycopg[binary]>=3.1" "pydantic>=2.6" pytest
# 1) migrations on a Supabase branch or `supabase start` local DB (has auth/storage/pg_trgm/pgvector)
python -m scripts.verify_migrations --dsn "$SUPABASE_DB_URL"           # expects 001–005 in supabase/migrations
# 2) tests on a THROWAWAY database (fixture drops schema public)
BITEME_TEST_DSN="$THROWAWAY_DSN" pytest -q tests                        # Supabase local
BITEME_TEST_DSN="$PLAIN_PG_DSN" BITEME_TEST_SHIM=1 pytest -q tests      # plain Postgres + pgvector
pytest -q tests                                                         # offline subset only
```
