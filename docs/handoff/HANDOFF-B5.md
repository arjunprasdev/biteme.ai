# HANDOFF-B5

## Summary (≤10 lines)
B5 moves photo menus onto **Sarvam Document AI Extract**, again as an overlay on B4 (the v1 repo was not available here).
- **One Extract job per page**, all pages submitted in parallel up front with `Idempotency-Key = {task_id}:{page_no}`; job ids saved with `set_external_ref` before polling, so a restarted worker re-attaches instead of resubmitting.
- **Per-page isolation:** each page is its own optional checkpoint. A failed or rejected page falls back to the v1 OCR hook, or fails alone. Every finished page streams a provisional review card.
- **Review keeps the user's work:** `menu_items` is filled (confidence, source location, veg flag, `user_edited`); `verify_menu {draft: true}` saves edits that survive a reload.
- **Declared kcal** → provenance `declared`, citing a `nutrient_sources` row of kind `menu`; ranked combos use those values; reco items link back to the menu row.
- **Extraction cache** by image hash (migration **010**). Classify and the Gemma fast path are hooks only, off until the B0 spikes approve them.
- Tests: **187 passed** (16 new). **No live Document AI call was made** (no key) — the provider is tested with mocked HTTP and a scripted fake.

## Files added / changed (path — purpose)
New
- `backend/app/providers/sarvam_docai.py` — Extract client (submit / status / results / wait), `MENU_SCHEMA`, `SCHEMA_VERSION`, `DocAIRejected`, `default_docai()`.
- `backend/app/services/menu/store.py` — `ImageStore`, `LocalImageStore`, `SupabaseImageStore`, `default_image_store()`.
- `backend/app/services/menu/extract.py` — `normalize_extract` (three annotation shapes, low-confidence rules).
- `backend/app/services/menu/cache.py` — extraction cache get/put.
- `backend/app/services/menu/items.py` — `menu_items` seed / apply edits / record match; `menu` nutrient source.
- `supabase/migrations/010_menu_extract_cache.sql` — cache table (service-only, RLS on).
- Tests: `backend/tests/test_b5_offline.py` (8), `backend/tests/test_b5_menu.py` (8), `backend/tests/b5_support.py`.

Changed
- `app/tasks/menu_review.py` — rebuilt: `reader` fixed per task; Extract path `prepare_pages → [fast_read] → extract_page_N → review → match → rank`; OCR/text paths unchanged (B3 step names kept).
- `app/actions/handlers/menu.py` — `start_menu_review` sets `reader` / `fast_path` / `classify`; `verify_menu` gains `draft`.
- `app/domain/contracts.py` — `MenuItemReview` + `description`, `source_location`; `verify_menu` args + `draft`.
- `app/services/reco/service.py` — `reco_items.menu_item_id` and `components[].menu_item_id` filled for restaurant recommendations.
- `app/api/v3/runtime.py` — builds `docai` and `image_store` services.
- `app/providers/resilience.py` — `supabase_storage` policy (20 s).
- `app/services/outbox/dispatcher.py` — purges expired cache rows.
- `scripts/verify_migrations.py` — expects `menu_extract_cache`.
- `docs/CONTRACTS.md` (§4.2, §4.4, §7.1, §7.5 + new **§9**), `docs/BUILD-PHASES.md`, `.env.example.b0-additions` (B5 block).

## Public interfaces (merged into CONTRACTS.md §9)
- `SarvamDocAI` API and job lifecycle (§9.1); `normalize_extract` (§9.1).
- `menu_review` steps, events, statuses and result (§9.2); services `docai`, `image_store`, `menu_reader` (OCR fallback), `menu_classifier`, `menu_fast_reader`.
- `verify_menu {draft?}` (§9.3); `menu_items_review` page statuses `done · failed · pending · not_menu`, items with `menu_item_id`, `description`, `source_location` (§4.2).
- Migration 010 + image store (§9.4).

## DB changes
- **New migration `010_menu_extract_cache.sql`** (idempotent). Applied 001→010 twice with `scripts.verify_migrations --with-shim` → OK.
- Now written: `menu_items.{page_no, extract_confidence, source_location, veg_flag, user_edited, resolution_id, nutrition, provenance, food_id, match_score, declared}`, `menu_scans.status` values `classifying`, `extracting`, `partially_done`, `reco_items.menu_item_id`, `nutrient_sources` rows of kind `menu`.

## Env vars added
`BITEME_MENU_READER` (extract), `BITEME_DOCAI_MODE` (basic), `BITEME_DOCAI_PAGE_WAIT_SECONDS` (90), `BITEME_MENU_LOW_CONF` (0.75), `BITEME_UPLOAD_DIR` (dev), `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY` (image store; MERGE: reuse v1's names/client if different).

## Decisions made + reason
1. **Submit every page first, then poll page by page.** Document AI runs the jobs in parallel on its side, while each page stays its own checkpoint. Pages stream in page order: a fast page 4 waits for page 3's poll, but no later than that.
2. **Two re-attach layers:** the `{page_no: job}` map is committed after each submit, and Document AI's own Idempotency-Key covers a page sent just before a crash. The test proves one job per page even when a submit was in flight during the crash.
3. **Reader fixed at task start** (`input.reader`): the step list never changes if config changes between a crash and a restart. Without Document AI the B3 OCR path is used unchanged, so the B3 kill/resume acceptance still passes.
4. **Classify and Gemma fast path are hooks, not implementations.** B0 has not confirmed Classify parameters or measured Gemma (s06/s08 PENDING), and B0's default for the fast path is NO-GO.
5. **Draft edits live on the server**: `menu_items` plus a refreshed `waiting_user` event. A reload (or another device) gets the edited list from `GET /api/tasks/active`, not only from IndexedDB.
6. **Global cache by image hash**, normalised items only (no user ids or paths); 30-day TTL. The same menu photo is never extracted twice.
7. **Printed kcal outside 5–5000 is not trusted** (flagged for review instead), because a misread "kcal" would win ranking as `declared`.

## Deviations from ARCHITECTURE-v3.1 (and why)
- §5.2 `extract_page[n]` "parallel": jobs run in parallel at Document AI; our steps poll sequentially (one checkpoint per page). Same total latency, stable step order.
- §5.2 `classify_page[n]` steps folded into `prepare_pages` behind the `menu_classifier` hook (parameters unconfirmed).
- §5.2 fallback "Parse text": the fallback is the existing v1 OCR hook (`menu_reader`). No Document AI Parse/digitisation call was added because its endpoint was not verified in B0.
- New table `menu_extract_cache` (010) — the architecture lists "menu extraction by image hash" as a global cache but no migration had it.

## Tests: what ran, results (honest); what could not run
Environment as B4 (Python 3.12.16, PostgreSQL 16.2 + pgvector 0.6.2, Supabase shim).
- `pytest backend/tests` → **187 passed** (171 earlier + 16 B5). B3 kill/resume + B5 menu suites re-run twice more → passed.
- `python -m scripts.verify_migrations --with-shim --v1-dir tests/db/v1_baseline` on a fresh DB → OK (001→010 twice).
- `pytest backend/spikes/test_offline.py` → 7 passed.
- Acceptance (`test_b5_menu.py`, scripted Document AI fake, real DB, HTTP via TestClient):
  - **4-photo scan streams pages as they finish:** all 4 jobs submitted before any polling. Card sequence: `[done,pending,pending,pending]` → `[done,done,pending,pending]` → `[done,done,failed,done]`.
  - **One failed page does not block others:** page 3's job failed with no OCR fallback; pages 1, 2 and 4 completed; task ended `partially_succeeded`; scan status `partially_done`.
  - **Edits survive reload:** a `draft` save shows up in `/api/tasks/active`; `menu_items.user_edited` was set; finishing from the reloaded list succeeded.
  - **Ranked combos use declared values:** "Masala dosa" printed at 410 kcal has provenance `declared` with `kcal = 410` in `menu_items` and in every reco component, and cites a `menu` source.
  - Also tested: crash mid-submit → re-attach (one job per page); cache hit on the same photo; slow job → retry and re-attach without resubmitting; rejected submit → OCR fallback; classify hook (`not_menu`, never sent to Extract); fast-path provisional card replaced by Extract items; no Document AI → `reader='ocr'`.
- **Not run:** any real Document AI call (no key) — status field name, `annotations` shape, per-page latency, image limits and Classify parameters remain unverified until spike s06 runs. No Supabase Storage download was tested (only `LocalImageStore`). No v1 integration.

## Open issues / TODO for later phases
- Run s06 (and s08 for Gemma) with a key; check `normalize_extract` against a real `annotations` payload; tune `BITEME_MENU_LOW_CONF` and `BITEME_DOCAI_MODE`.
- Wire `menu_classifier` once Classify parameters are known, and `menu_fast_reader` only if s08 says GO.
- `SupabaseImageStore` endpoint and env names are assumptions — prefer v1's storage client at merge.
- Webhook completion instead of polling (ARCHITECTURE §12 open decision).
- Pages stream in page order, not completion order (decision 1). If real latency differs a lot by page, consider per-page child tasks.
- `menu_extract_cache` is global by image hash. Revisit if users upload non-menu photos regularly (the classify gate would help).
- Frontend F4: render per-page statuses (`pending/failed/not_menu`), highlight `low_confidence_fields`, use `verify_menu {draft:true}` for autosave.
- v1 merge items from HANDOFF-B3 still apply (`menu_reader` = v1 OCR, `validate_upload_path`).

## How to run / verify this phase
```bash
cd backend
export BITEME_TEST_DSN=postgresql://…/throwaway BITEME_TEST_SHIM=1
python -m pytest -q tests                                   # 187 expected
python -m pytest -q tests/test_b5_menu.py tests/test_b5_offline.py
python -m scripts.verify_migrations --dsn "$FRESH_DB" --with-shim --v1-dir tests/db/v1_baseline
# live: SARVAM_API_KEY=… BITEME_UPLOAD_DIR=./uploads uvicorn --factory app.api.v3.standalone:create_app
#   upload photos to ./uploads/<user_id>/scan1/p1.jpg … then
#   POST /api/actions/start_menu_review {"images":["<user_id>/scan1/p1.jpg", …]} and follow events_url
```
