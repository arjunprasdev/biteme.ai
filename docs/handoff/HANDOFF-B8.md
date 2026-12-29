# HANDOFF-B8

## Summary (≤10 lines)
B8 adds **personal and place-aware intelligence**, again as an overlay on B7 (the v1 repo was not available here). No migration: 008 already had every table/column.
- **Location service:** GPS (consented, rounded, matched to a launch-city gazetteer — never guessed) → IP geolocation (`ipinfo`, optional, not live-tested) → profile; stored in `user_locations`; `PUT /api/me/location`; `set_location` is undoable.
- **Region-aware priors and sources:** graded region fit (state > country) in candidate order and scoring; the resolver prefers the user's country dataset on ties (IN: INDB, US: USDA); every chip says "<source> · Based on <place> sources" only when the source really is from that place.
- **Memory:** deterministic stated-fact parser → `user_memory`; dislikes/allergies/diet become hard filters at once; `GET/PUT/DELETE /api/memory`; orchestrator/verifier/agent read views (v3.1 §2.5). `recall` and `my_patterns` implemented.
- **Meal context** written on every log; **preference_stats** with shrinkage + min support; patterns published as inferred facts the user can reject; ranker `context_fit` with evidence text; rejected patterns never nudge ranking.
- **Home picks** precomputed (app open, slot change, after logs, after habit rebuild); warm `GET /api/home-picks` = one PK read (3.9 ms measured in-process).
- Tests: **261 passed** (234 earlier + 27 B8). Reco golden 60/60, voice golden 40/40. **No live IP-geolocation call was made.**

## Files added / changed (path — purpose)
New
- `backend/app/services/personal/places.py` — region keys (`Region.levels()`), labels, gazetteer lookup, nearest city, dataset/cuisine → country.
- `backend/app/services/personal/location.py` — `refresh` (precedence + consent), `current` (no provider call), `IpinfoGeo`, `default_ip_geo`, `public_ip`.
- `backend/app/services/personal/region.py` — `dish_fit`, `template_fit`, `preferred_datasets`, `shared_place`, `source_chip`.
- `backend/app/services/personal/memory.py` — `parse_fact`, `effects`, `memory_version`, `orchestrator_view`, `verifier_view`, `nutrition_agent_view`.
- `backend/app/services/personal/meal_context.py` — `capture` (log-time context), `daypart`, `season`, `day_type`, `is_travel`, `current_keys`.
- `backend/app/services/personal/context_prefs.py` — `compute` (pure maths), `rebuild` (stats + pattern facts), `ContextFit`, `fit_factory`.
- `backend/app/services/personal/home_picks.py` — `read`, `schedule`, `compute`, `context_hash`, `after_change`.
- `backend/app/tasks/precompute_picks.py` — task kind `precompute_picks`.
- `backend/app/actions/handlers/personal.py` — `remember_preference`, `forget_preference`, `set_location` (+ inverses), `recall`, `my_patterns`.
- `backend/app/api/v3/personal.py` — `PUT /api/me/location`, `GET /api/memory`, `PUT/DELETE /api/memory/{memory_id}`, `GET /api/home-picks`.
- `backend/data/places_v1.json` (21 launch cities, IN/US state names, dataset/cuisine → country), `data/season_map_v1.json`, `data/festivals_v1.json` (deliberately empty).
- Tests: `tests/test_b8_personal.py` (5, HTTP acceptance), `tests/test_b8_prefs.py` (5, DB), `tests/test_b8_offline.py` (17 incl. parametrised), `tests/b8_support.py`.

Changed
- `app/services/reco/context.py` — region from the location service; stated allergies/dislikes/diet merged into hard filters; `likes`, `memory_version`, `region`, snapshot `place`.
- `app/services/reco/engine.py` — `Combo.region_fit` (graded), `context_fit` + evidence, region-prior candidate order, `context_fit` evaluator hook.
- `app/services/reco/scoring.py` — `region_fit` (weight 0.10, was a 0.05 yes/no), `context_fit` weight 0.08 + evidence reason.
- `app/services/reco/service.py` — builds `ContextFit`; each `reco_item` gets `source_chip`; evidence kept in the top-3 reasons.
- `app/services/nutrition/resolver.py` — dish rung tie-break by the user's country dataset.
- `app/services/intake_v3.py` — `create_meal(..., context=)` writes meal context; `on_intake_changed` → `home_picks.after_change` (expire + precompute).
- `app/actions/handlers/intake.py` — `confirm_log` accepts optional `context {channel?, company?, occasion?}` (validated, extra keys rejected).
- `app/actions/handlers/misc.py`, `reco.py`, `common.py` — place-aware chips; B8 actions no longer deferred; `user_region_key` uses the location service.
- `app/assistant/orchestrator.py` — semantic memory via `orchestrator_view`; `today.place`.
- `app/db/repos/context.py` — `invalidate_home_picks` expires instead of deleting (stale picks stay servable).
- `app/db/repos/tasks.py` — `list_active` excludes `precompute_picks` (background work is never a resume card).
- `app/api/v3/runtime.py` — registers B8 handlers/task/routes; `ip_geo` service; analytics sender always on: v1 rebuild (if wired) → `context_prefs.rebuild` → picks.
- `app/domain/contracts.py` — `SourceChipCard.place`, `RecoItemCard.source_chip`, `confirm_log` args.
- `app/providers/resilience.py` — `ip_geo` policy (3 s / 3 / 60 s).
- Tests updated for intended behaviour changes: `test_b3_actions.py`, `test_b3_api.py`, `test_b4_offline.py` (B8 actions are no longer 501 — the deferred example is now `delete_account_data`); `test_b6_research.py` (see Decision 9); `evals/reco_rules.py` one location expectation (see Decision 10).
- `docs/CONTRACTS.md` (§4.2, §4.4, §5, §7.3, §7.5, §8.4 + new **§12**), `docs/BUILD-PHASES.md`, `backend/.env.example.b0-additions` (B8 block).

## Public interfaces (merged into CONTRACTS.md §12)
- Routes: `PUT /api/me/location`, `GET /api/memory?include=`, `PUT /api/memory/{id}`, `DELETE /api/memory/{id}`, `GET /api/home-picks?slot=` (all already listed in §4.5 since B1).
- Actions implemented: `recall`, `my_patterns`, `remember_preference`, `forget_preference`, `set_location`; `confirm_log` gains `context?`.
- Task kind `precompute_picks` (already in `TaskKind`).
- Cards: `source_chip.place?`; `reco_item.source_chip?`.
- Services/functions: `location.refresh/current`, `region.source_chip/dish_fit/template_fit/preferred_datasets`, `memory.parse_fact/effects/orchestrator_view/verifier_view`, `meal_context.capture`, `context_prefs.rebuild/ContextFit`, `home_picks.read/schedule/compute`; service `ip_geo`.

## DB changes
None (no migration). Now written: `user_locations` (source gps/ip/profile), `profiles.location_consent/home_city/home_country/region_state` (via `set_location`), `meal_logs.daypart/day_type/season/place_region_key/is_travel/channel/company/occasion`, `preference_stats`, `user_memory` (stated facts; inferred `pattern:*` facts from the habit builder), `home_picks_cache`. Migrations 001→011 verified twice on a fresh DB.

## Env vars added
`BITEME_IPGEO_PROVIDER` (none), `BITEME_IPGEO_TOKEN`, `BITEME_TRUST_PROXY` (0), `BITEME_GPS_MATCH_KM` (50), `BITEME_GPS_FRESH_HOURS` (12), `BITEME_PREF_WINDOW_DAYS` (180), `BITEME_PREF_SHRINK_K` (5), `BITEME_PREF_MIN_COUNT` (3), `BITEME_PREF_MIN_LIFT` (1.3), `BITEME_PICKS_TTL_MINUTES` (180).

## Decisions made + reason
1. **GPS → place via a bundled gazetteer, no reverse-geocoding service.** Adding a second geo provider for 21 launch cities was not worth the dependency; a fix farther than 50 km from a known city falls back to IP/profile rather than being guessed. Extend `places_v1.json` per launch city.
2. **IP lookup needs consent** (`gps` or `ip_only`); NULL consent (never asked) = profile only. IP location is personal data too.
3. **Region is a weighted feature, never a filter.** Graded fit (state 1.0, country 0.5) with weight 0.10 (B4's 0.05 yes/no state match could not move a US user away from Indian combos). Nothing is hidden because of place.
4. **Honest chips:** "Based on <place>" names the most specific level actually shared by the source and the user; USDA values in Bengaluru carry no place phrase; mixed combos name each source family.
5. **Memory parsing is deterministic** (regex → typed keys), matching the v3.1 write policy (stated facts stored immediately, no model guess). Unparsed text is kept as a `note:` shown to the user and the orchestrator, never used for ranking.
6. **Stated dislikes/allergies/diet are hard filters at once** (same `violation()` path as the profile), so "I don't eat paneer" removes paneer from the very next recommendation.
7. **Patterns are inferred memory facts** with evidence ids, so the existing `user_memory` lifecycle gives reject-and-never-reassert for free; `ContextFit` additionally skips rejected keys.
8. **Home-picks freshness by invalidation, not by recomputing a hash on the warm path.** Warm read = one PK lookup; every input change expires the rows (stale picks remain visible while a task refreshes them). The hash is stamped for tracing and to skip duplicate work.
9. **B6 test fixture updated, rule unchanged:** research jobs now carry the user's real region; `chaipoint.com` is trusted for `IN-KA-Bengaluru` only, so the test user now has a Bengaluru home city. Before B8 the job region was empty, which matched any region.
10. **Country-level region key:** a profile with only `home_country` now yields `IN` (spec: "region_key like IN-KA-Bengaluru, US-CA, IN"); B4's golden expected `None` — expectation updated.
11. **Default channel 'cooked' for home logs** (correctable via `confirm_log.context.channel`) so channel-based patterns have data; restaurant logs/sessions → `eat_out`.

## Deviations from ARCHITECTURE-v3.1 (and why)
- §7.1 `place_context` is stored as `place_region_key` + `is_travel` (the columns 008 actually has).
- §7.2 min support "≥3 occurrences across ≥2 weeks" is implemented as ≥3 meals across ≥2 **ISO weeks**.
- §4.2 "precompute on app open": the client's app-open call is `GET /api/home-picks` (and optionally `PUT /api/me/location {}`); there is no separate "app open" endpoint.
- v1 Garden "Food DNA feedback" (`habit_profiles.feedback`) is **not** read for rejections — its format was not available; B8 rejection lives in `user_memory.status='rejected'`. Map v1 feedback at merge.
- `day_type='festival'` is supported but the festival list ships empty (dates not verified).

## Tests: what ran, results (honest); what could not run
Environment as B7 (Python 3.12.16, PostgreSQL 16.2 + pgvector 0.6.2, Supabase shim).
- `pytest backend/tests` → **261 passed** (234 earlier + 27 B8); same with `-p no:randomly`.
- `python -m scripts.verify_migrations --with-shim --v1-dir tests/db/v1_baseline` on a fresh DB → OK (001→011 twice).
- `pytest backend/spikes/test_offline.py` → 7 passed.
- `python -m evals.reco_rules --no-record` → **60/60** (p50 28.9 ms, p95 74.0 ms); `python -m evals.voice` → **40/40**, audio coverage 40/40 (fake providers, as in B7).
- Acceptance (`test_b8_personal.py`, HTTP via TestClient, real DB, worker driven by the test):
  - **Bengaluru vs simulated US-CA (GPS San Jose):** "Vegetable fried rice" → INDB 330 kcal, chip "INDB · Based on India sources" vs USDA 410 kcal, chip "USDA · Based on US sources". Recommendation lists differ: Bengaluru leads with Beans poriyal + Sambar… and Masala dosa + Sambar ("popular where you are"); US-CA leads with Margherita pizza and includes Veg ramen, Pasta primavera, Veggie burger (USDA-sourced items chip "Based on US sources"). Coordinates stored rounded (12.97, 77.59).
  - **Home picks instant:** cold GET → `missing` + task (not a resume card); after the task → `fresh`, `served_ms` 3.9 (in-process, one PK read; ~21 ms TestClient wall time), next slot precomputed; a confirmed log → `stale` (old picks still shown) → recomputed with a new hash and the eaten kcal.
  - **Memory CRUD affects the next recommendation:** paneer combos present → "I don't eat paneer" (undo card) → GET lists it → next reco has no paneer and lists "you avoid paneer" → PUT to "I don't eat mushrooms" → paneer back → DELETE (undo card) → undo restores; remember-undo restores the previous same-key fact; orchestrator view carries the fact.
  - Location precedence (no consent → GPS ignored; ip_only + public IP → IP; private IP never sent; far GPS not guessed; consent none deletes; set_location undo restores row + consent), meal context incl. travel (US while home KA), company/occasion, invalid company → 422.
- DB (`test_b8_prefs.py`): shrunk stats with evidence, pattern facts updated in place, ranking reason "You often have dal in the evening (8 meals)", rejection removes the boost and survives rebuilds, one-week history → no pattern, sender runs v1 → prefs → schedules picks, `recall` by place/dish/time.
- Offline (`test_b8_offline.py`): fact parsing, places, priors, chips, daypart/season/day-type/travel rules, shrinkage maths, ContextFit, ipinfo request shape (mocked HTTP) + cache + private-IP filter.
- **Not run:** any live IP-geolocation call (no token) — the ipinfo field names are from its public docs; Supabase itself; a browser client; v1 integration (v1 habit builder and Food DNA feedback were not available).

## Open issues / TODO for later phases
- **Verify ipinfo live** (or pick another provider) and its terms; tune `BITEME_GPS_MATCH_KM` and extend `places_v1.json` for every launch city.
- **City-scoped trusted domains vs country-level users (B6 interaction):** a user whose region is only `IN` cannot get a `chaipoint.com` (IN-KA-Bengaluru) panel verified. Consider scoping national chains at country level in `trusted_domains_v1.json`.
- **Festival dates** — add verified dates per region before relying on festival patterns.
- **Season map** is a heuristic (incl. Tamil Nadu north-east monsoon); review regionally. US spring/autumn are NULL by design.
- **Fact parser coverage:** English patterns only; non-English facts arrive as the English gloss from voice (B7) but typed Indic text becomes a `note:`. Consider Translate before parsing for typed text.
- **Synthetic catalog realism:** Margherita pizza still appears in Bengaluru lists (lower), and the demo catalog has no city/US region tags — real INDB/USDA data (B2 data run) is needed to judge priors properly.
- **Precompute churn:** each precompute persists a `reco_sessions` row (so picks are choosable). Purge old unused picks sessions in B9.
- **MERGE:** wire v1's habit builder as `services["habit_rebuild"]` (runs before `context_prefs.rebuild`); map v1 `habit_profiles.feedback` rejections onto `pattern:*` facts; frontend F6 owns consent/location UI and memory screens.

## How to run / verify this phase
```bash
cd backend
export BITEME_TEST_DSN=postgresql://…/throwaway BITEME_TEST_SHIM=1
python -m pytest -q tests                                   # 261 expected
python -m pytest -q tests/test_b8_personal.py tests/test_b8_prefs.py tests/test_b8_offline.py -s   # prints warm served_ms
python -m evals.reco_rules --dsn "$BITEME_TEST_DSN" --no-record   # 60/60
python -m scripts.verify_migrations --dsn "$FRESH_DB" --with-shim --v1-dir tests/db/v1_baseline
# manual (standalone app):
#   uvicorn --factory app.api.v3.standalone:create_app
#   PUT /api/me/location {"consent":"gps","lat":12.97,"lon":77.59}  → IN-KA-Bengaluru
#   POST /api/actions/resolve_nutrition {"dish":"…"}  → card.label "… · Based on India sources"
#   PUT /api/me/location {"lat":37.34,"lon":-121.89} → US-CA-San Jose; repeat and compare
#   GET /api/home-picks  (missing → task) … again → fresh, served_ms
# IP fallback (live, not run in B8): BITEME_IPGEO_PROVIDER=ipinfo BITEME_IPGEO_TOKEN=… with consent ip_only
```
