# HANDOFF-B1

## Summary (≤10 lines)
- Landed migrations **006–008** in `supabase/migrations/` (now canonical). The review found **one real bug**: 007's
  seed gave four USDA datasets the same URL while `nutrient_sources.url` was unique, so **007 failed on every fresh
  database**. Fixed by scoping URL uniqueness to web pages (`nutrient_sources_web_url`). No other conflicts with v1.
- Verified on a local Postgres 14 (Supabase stand-ins): fresh DB 001→008 **applied twice** cleanly. A v1 DB **with
  data** upgraded through 006–008 with no loss. The **v1 app booted** on it and 15 existing-flow smoke checks passed.
- `app.domain.models`: Literal enums for every DB check list (47) plus `TaskEvent`, `NutritionFacts` and `SourceRef`.
  `MealLogIn.source` now accepts `assistant`, and `Provenance` adds usda / web_published / derived.
- Six repositories (tasks, outbox, actions, memory, food_graph, context) with opt-in shared transactions. Invariants are
  enforced in SQL and covered by integration tests on a real Postgres.
- `docs/CONTRACTS.md` is now authoritative: enums, event envelope + per-type data, cards, nutrition object, Action
  Registry with inverses, routes by phase, storage invariants.
- **Not done (by design):** `009_embedding_index.sql`, because the B0 embedding dimension is still unmeasured.

## Files added / changed (path — purpose)
| Path | Purpose |
|---|---|
| `supabase/migrations/006_v3_runtime.sql` | Added verbatim from the build pack |
| `supabase/migrations/007_food_graph.sql` | Added; **fix**: `nutrient_sources_url` → `nutrient_sources_web_url` (web pages only) |
| `supabase/migrations/008_context_personalisation.sql` | Added verbatim |
| `backend/app/domain/models.py` | All DB-backed enums as Literals; v1 inline literals named (`Sex`, `ActivityLevel`, `MealLocation`, …); `TaskEventType`, `VoiceEventType`, `CardType`; models `SourceRef`, `NutritionFacts`, `TaskEvent`; `MealLogIn.source: MealLogSource` |
| `backend/app/core/errors.py` | `Conflict` (409) |
| `backend/app/db/repos/base.py` | `Repo.transaction()`; `one/all/exec(..., conn=None)` so several calls can share a transaction |
| `backend/app/db/repos/tasks.py` | `TasksRepo`: tasks, steps, events |
| `backend/app/db/repos/outbox.py` | `OutboxRepo` |
| `backend/app/db/repos/actions.py` | `ActionLogRepo` (idempotency, undo, risk policy) |
| `backend/app/db/repos/memory.py` | `MemoryRepo`: conversation_state, interaction_log, user_memory |
| `backend/app/db/repos/food_graph.py` | `FoodGraphRepo` + `resolution_key()` + `vector_literal()` |
| `backend/app/db/repos/context.py` | `ContextRepo`: user_locations, preference_stats, home_picks_cache |
| `backend/app/db/repos/__init__.py` | `Repos` gains `tasks, outbox, actions, memory, food_graph, context` (optional, default None) |
| `backend/app/db/schema.py` | Fail-fast check covers every v3.1 column the repos use; the message names 001–008 |
| `backend/scripts/check_migrations.py` | Applies all migrations twice to a fresh DB and checks backend columns; `--plain-postgres` stand-ins |
| `backend/tests/test_domain_enums.py` | Parses every `check (col in (...))` in the migrations ↔ enums; unmapped checks fail |
| `backend/tests/test_v31_repos.py` | Integration tests for all six repos (skipped without `TEST_DATABASE_URL`) |
| `docs/CONTRACTS.md` | Authoritative contracts (see § Public interfaces) |
| `README.md` | Migration list 001→008, deploy order, `check_migrations` |
| `docs/handoff/HANDOFF-B1.md` | This file |

## Public interfaces (signatures, routes, event types, action names) — also merged into CONTRACTS.md
- **Enums:** CONTRACTS §2 (47 DB check lists ↔ `app.domain.models` Literals). **Event envelope:** `TaskEvent {v:1,
  task_id, seq, type, ts, data}` with per-type `data` (§3). **Cards** (§4). **Nutrition object:** `NutritionFacts`
  (§5). **Action Registry:** names, risk, args, inverse (§6). **Routes** by phase (§7). **Storage invariants** (§10).
- **Transactions:** `async with repos.tasks.transaction() as conn:` then pass `conn=conn` to any repo method.
- **TasksRepo:** `create(user_id, kind, input, *, idempotency_key, parent_task_id, max_attempts, ttl_hours)`,
  `get`, `active_for_user`, `claim(worker_id, *, limit, lease_seconds, kinds)`, `heartbeat`, `fail_exhausted`,
  `wait_for_user`, `complete(task_id, result, *, status)`, `fail(task_id, error, *, retry_in_seconds)`, `cancel`,
  `resume(task_id, user_id, *, input_patch)`, `steps`, `get_step`, `start_step(task_id, step_no, name, *, input_hash)
  → None if already succeeded`, `set_external_ref`, `checkpoint(task_id, step_no, output, *, status, external_ref)`,
  `wait_step`, `fail_step`, `append_event(task_id, type, data)`, `events_since(task_id, after_seq, *, user_id, limit)`.
- **OutboxRepo:** `enqueue(kind, payload, *, user_id, task_id, dedupe_key, delay_seconds) → id | None`,
  `claim(*, limit, lease_seconds, kinds)`, `mark_sent`, `mark_failed(id, error, *, retry_in_seconds, max_attempts)`,
  `release_stuck`.
- **ActionLogRepo:** `record(user_id, action, *, risk, channel, args, idempotency_key, result, undo_payload,
  undo_window_seconds=10, task_id) → row | None (duplicate key)`, `set_result`, `by_key`, `get`,
  `claim_undo(user_id, action_id=None)`, `recent`.
- **MemoryRepo:** `open_conversation`, `current_conversation`, `get_conversation`, `save_turn(user_id, conversation_id,
  working, *, summary, language)`, `end_conversation`, `log_interaction`, `interactions`, `list_memory`,
  `remember(user_id, *, fact_key, text, source, kind, value, confidence, evidence_ids) → row | None (policy)`,
  `correct_memory`, `reject_memory`, `delete_memory`.
- **FoodGraphRepo:** `source_by_code`, `sources`, `upsert_web_source`, `add_source`, `upsert_ingredient(canonical_name,
  name_norm, …)`, `search_ingredients`, `set_ingredient_nutrients`, `ingredient_nutrients`, `create_recipe(food_id,
  origin, ingredients, …)`, `active_recipe(food_id, origin=None)`, `upsert_product`, `product_by_barcode`,
  `search_products`, `get_resolution`, `put_resolution(… ) → None if it would downgrade final→provisional`,
  `upsert_embedding`, `nearest`, `trusted_domains`, `active_rules`, `meal_templates`. Module: `resolution_key(dish_norm,
  portion, *, place, region_key, rules_version)`.
- **ContextRepo:** `get_location`, `set_location(user_id, *, region_key, source, city, state, country, lat, lon)`,
  `clear_location`, `replace_preference_stats`, `preference_stats`, `get_home_picks`, `put_home_picks(…, ttl_minutes)`,
  `invalidate_home_picks`.
- **Errors:** `app.core.errors.Conflict` (409); idempotency misuse → code `idempotency_conflict`.
- **CLI:** `python -m scripts.check_migrations --database-url URL [--plain-postgres]`.
- No HTTP routes were added in B1.

## DB changes (migrations applied, new columns used)
- New files `006_v3_runtime.sql`, `007_food_graph.sql` (with the seed fix) and `008_context_personalisation.sql`. Run
  order 001 → 008; all idempotent.
- 007 change: `drop index if exists nutrient_sources_url;` and `create unique index if not exists
  nutrient_sources_web_url on nutrient_sources(url) where kind = 'web_page' and url is not null`.
- **Deploy order for the live project:** run 006, 007 and 008 in the Supabase SQL editor *before* deploying this
  backend. `verify_schema` refuses to start without them (checked: a v1-only DB is refused with the 001–008 message).
- Used by code now: every column of the 20 new tables (listed in `app/db/schema.py`). Not yet used: the v3.1 columns
  added to v1 tables (`menu_items.resolution_id/page_no/…`, `reco_items.is_anchor/components/…`,
  `meal_log_items.resolution_id/sources`, `foods.role/…`, `meal_logs.daypart/…`, `profiles.location_consent/…`).

## Env vars added
- `TEST_DATABASE_URL` (tests only): a **throwaway** database migrated 001–008. The tests write to `auth.users`; never
  point it at a real project. No app env vars were added.

## Decisions made + reason
1. **Enums as `Literal` aliases** (not `Enum` classes). This matches the existing models and JSON, and `get_args()` feeds the drift test.
2. **The enum test maps every check list in 001–008**, not only the ten named in the scope. A new constraint without an enum then fails CI, and the v1 inline literals got names.
3. **Repository file names follow the repo's convention** (`tasks.py` / `TasksRepo`, container attribute `repos.tasks`), not `tasks_repo`.
4. **New `Repos` fields default to None.** The in-memory v1 fakes keep working; phases that use a repository add its fake (B3+).
5. **Invariants live in SQL:** idempotent task create, `SKIP LOCKED` claims, skip-succeeded steps, gapless event seq, one undo inside the window, risk/undo pairing, memory write policy, final never downgraded, rounded coordinates. Services can't bypass them, and the integration tests prove them.
6. **`ai_tasks` idempotency is globally unique** (006 index), so `TasksRepo.create` raises 409 when a key comes back for another user or kind. Without that check, one user could read another's task.
7. **`append_event`:** a row lock on the task, then the insert as a separate statement. A single-statement `FOR UPDATE` CTE could hand out duplicate seq numbers under READ COMMITTED.
8. **Memory delete erases text and value but keeps the key**, so the same inference is not re-created (v3.1 §2.5).
9. **Action Registry:** `delete_meal` is `reversible_write`, because meals are soft-deleted and Undo restores them. `confirm_write` is reserved for `delete_history` / `delete_account_data` (v3.1 §6.3). Added `choose_dish` (v3.1 §6.3 "choose a dish").
10. **Fail-fast schema check now requires 006–008.** This matches the module's purpose ("fail fast when migrations do not match the active repository SQL").

## Deviations from ARCHITECTURE-v3.1 (and why)
- 007 index renamed and scoped (see DB changes). The provided file could not run on a fresh database.
- No `009_embedding_index.sql`: the HNSW index needs a fixed dimension, which is still pending from B0.
- §13.1 `eval_runs`: no repository yet. Nothing writes evals before B9.
- Location precedence (GPS → IP → profile) is not enforced in `ContextRepo`; it belongs to the B8 location service. The repo only stores the chosen value, rounded.
- `choose_dish` appears in the Action Registry although the §2.4 tool catalogue omits it. §6.3 lists "choose a dish" as reversible_write.

## Tests: what ran, results (honest); what could not run
All on the build machine: a local Postgres 14.17 (Homebrew), started in the session folder on port 55432 and stopped afterwards.
1. `python -m scripts.check_migrations --database-url …/biteme_check --plain-postgres`. The first run failed at 007 (`duplicate key … nutrient_sources_url … https://fdc.nal.usda.gov/`). After the fix: **16/16 file runs ok**; a final fresh DB has 37 tables and **all 385 backend columns present**.
2. **Upgrade path** (psql): fresh DB with 001–005, then rows using every v1 value (foods source indb/demo/estimate; 6 scan statuses; 5 provenances on menu and meal items; 4 meal sources), then 006–008. All applied with no row loss, and defaults were backfilled (`foods.version=1`, `profiles.home_country='IN'`).
3. **v1 app on the upgraded DB** (`uvicorn`, `DEV_AUTH_BYPASS=true`, Sarvam key empty so heuristics are used, scheduler off, 46 demo foods seeded). **15/15 PASS:** `/health`, `PUT /api/me/profile`, `GET /api/me`, `/api/home-preview`, `/api/home-recommendations`, `/api/intake/parse`, `POST /api/meals`, `POST /api/meals` with `source=assistant` + `web_published` (new values), `/api/intake/today`, `GET /api/meals`, `DELETE /api/meals/{id}`, `/api/habits`, `/api/menu-review` (text), `/api/verified-menu`, `/api/voice/text`.
4. **Fail-fast:** `verify_schema` on a DB with only 001–005 is refused with "Apply … 001_core.sql through 008_context_personalisation.sql".
5. `pytest -q` with `TEST_DATABASE_URL`: **56 passed, 2 skipped** (1 pre-existing, 1 pgvector). Without the DB: **50 passed, 8 skipped**. The enum test parsed 47 check lists; it was also confirmed to detect drift against the old v1 `Provenance`.
6. `compileall` ok. A stand-in unused-import check is clean. `ruff` is not installed here, so `ruff check` did not run.

**Could not run:**
- A real Supabase project (no access). `auth.users`, `auth.uid()` and `storage.buckets` were minimal stand-ins (`--plain-postgres`).
- pgvector is not installed locally, so 007 ran with a placeholder `vector` type and the embedding test was skipped. On Supabase, `create extension if not exists vector` is standard.

## Open issues / TODO for later phases
- **B0 live measurements still pending.** The embedding dimension is needed for `009_embedding_index.sql` (B2), plus the Clef and Gemma go/no-go and the latencies.
- **Live project:** apply 006–008 (Supabase SQL editor) before deploying the B1 backend; `check_migrations` can rehearse it on a fresh project first.
- `create extension if not exists vector` installs into the default schema (public). Supabase's linter prefers `with schema extensions`. Functionally fine; consider it when 009 is written.
- `products` dedupes only by barcode. USDA Branded rows without a barcode would duplicate on re-import, so B2 may add `unique (source_id, source_code)`.
- In-memory fakes for the six new repositories (B3+ when services use them).
- `app/api/routes/profile.py` still declares inline literals for sex / activity / diet (same values as the new aliases); left unchanged to avoid unrelated churn.
- Frontend labels for the new provenance values (CONTRACTS §2) belong to F2.
- The `.env.example` file is excluded from the AI assistant by org policy and was not touched (B1 adds no app env vars).

## How to run / verify this phase
```bash
cd backend && source .venv/bin/activate
# 1. Fresh database (Supabase project or local Postgres): apply 001-008 twice + column check
python -m scripts.check_migrations --database-url "$FRESH_DB_URL"            # add --plain-postgres for local PG
# 2. Unit tests (enum = DB check lists) + repository integration tests on that database
TEST_DATABASE_URL="$FRESH_DB_URL" python -m pytest -q
# 3. Existing project: run 006, 007, 008 in the Supabase SQL editor, then start the API
uvicorn app.main:app --reload --port 8000      # boots only when 001-008 are applied
```
