# HANDOFF-B2

## Summary (≤10 lines)
B2 delivers the no-LLM nutrition layer: deterministic classification, portion parsing and nutrient arithmetic; the
Nutrition Resolver ladder (cache → declared → product → dish → estimate) writing `nutrition_resolutions` with
provenance, sources, range, confidence and status; INDB→food-graph and USDA FDC ingest jobs; rules v1 + 36 meal
templates; an embeddings batch job; and two eval harnesses (coverage, accuracy).
**All code is tested on PostgreSQL 16 + pgvector with synthetic fixtures — 67 tests pass.**
**Not done: the real data run.** The INDB workbooks and USDA bundles could not be downloaded here (GitHub and
fdc.nal.usda.gov return 403 from this sandbox), so the ≥ 90 % coverage acceptance and the accuracy baseline are
**unmeasured**. They are one command each once the data is loaded (see "How to run").

## Files added / changed (path — purpose)
- `backend/app/services/nutrition/{rules,text,classify,portions,compute,resolver}.py` — NEW nutrition services.
- `backend/app/providers/sarvam_embeddings.py` — NEW EmbeddingGemma 2 client (prefixes; refuses dims ≠ `BITEME_EMBED_DIMS`).
- `backend/app/db/repos/food_graph.py` — + `put_rule`, `upsert_template`, `search_foods`, `search_products`, `food`,
  `source_by_id`, `upsert_ingredient`, `upsert_ingredient_nutrients`, `recipe_lines_with_nutrients`, `set_food_class`.
- `backend/data/rules/{classification_v1,nutrition_rules_v1,meal_templates_v1}.json` — NEW rule data (documented inside).
- `backend/scripts/{seed_rules,ingest_indb_graph,ingest_usda,embed_foods}.py` — NEW data jobs.
- `backend/evals/{resolve_coverage,nutrition_accuracy}.py`, `evals/dishes_200.txt` (221 dishes: 141 Indian, 80 global).
- `backend/tests/test_nutrition_offline.py` (27), `tests/test_b2_db.py` (12), `tests/fixtures/make_fixtures.py`.
- `backend/tests/db/supabase_shim.sql` — + exact pg_trgm `similarity()`/`%` stand-in (harness only; verified
  `similarity('word','two words') = 0.363636`, the pg_trgm documented value).
- `backend/requirements-b2.txt`, `backend/.env.example.b0-additions` (+ `BITEME_EMBED_DIMS`).
- `docs/CONTRACTS.md` §6 (new), `docs/ARCHITECTURE-v3.1-intelligence.md` §3.4 note, `docs/BUILD-PHASES.md` status.
- No migration added. No v1 file changed.

## Public interfaces — merged into CONTRACTS.md §6
`NutritionResolver.resolve(...) -> Resolution`; `classify`; `parse_portion`; `compute_lines` / `per_portion`;
`SOURCE_PRECEDENCE`; `load_rules` / `rules_version`; rule keys; data-job and eval commands; `provenance_chain` format.

## DB changes
None (uses 006–009). New rows: `nutrition_rules` (6 keys, v1 active), `meal_templates` (36), and whatever the ingest jobs load.

## Env vars added
`BITEME_EMBED_DIMS` (default 768). Existing `SARVAM_API_KEY`, optional `SARVAM_API_BASE`.

## Decisions made + reason
1. **Published values before computed.** For INDB/FNDDS dishes the dataset's own per-serving / per-100 g numbers are used; recomputation from ingredients is only a fallback (dishes without published values) and an eval tool. It avoids re-deriving numbers the publisher already validated.
2. **Match threshold 0.84 (RapidFuzz token-sort), no borrowing.** Below it the dish is unmatched → labelled estimate. Test: "hakka noodles" does not receive "teriyaki noodles with chicken" values.
3. **Embeddings only pick the family prior** for unmatched dishes; they never supply numbers.
4. **Computed recipes need ≥ 85 % gram coverage** by composition data, otherwise the rung is skipped.
5. **Estimate = family density prior × portion**, macros from energy-share priors, kcal range from density min/max, `status=provisional`, no sources, confidence 0.2–0.3.
6. **Declared kcal**: missing macros scaled from the matched reference; recorded in the chain and the reference is cited.
7. **Ingredient precedence** `ifct > indb > usda_foundation > usda_sr_legacy > indb_us_fct > indb_uk_fct > …`. INDB's US sheet is placed after USDA's own tables (same origin, USDA is the primary).
8. **Composition-sheet columns are not guessed silently.** Candidate headers + `--inspect` + `--map`; missing `code`/`kcal` aborts with the actual headers.
9. **Retention factors not applied** in B2: USDA_nrf covers vitamins/minerals; of our 8 nutrients only sodium has factors (~1.0).
10. **Accuracy metric without cooked weights:** macro-share MAE (yield-independent) + kcal/100 g MAPE after fitting median implied yield per family on the non-held-out dishes. Fitted yields are printed → candidates for `yield_factors` v2.
11. Branded products without a barcode are skipped (barcode is the idempotency key).

## Deviations from ARCHITECTURE-v3.1 (and why)
- §3.4 ladder order kept; "INDB recipe" rung means *published INDB values first, recipe compute second* (decision 1).
- Region: B2 uses `region_key` for product scoping and the cache key only; city/state web sources arrive with B6.

## Tests: what ran, results (honest); what could not run
- Ran: `BITEME_TEST_DSN=<pg16> BITEME_TEST_SHIM=1 pytest -q backend/tests` → **67 passed** (B1 28 + B2 39).
- Ran: `pytest -q backend/tests` (no DB) → **35 passed, 32 skipped**.
- Ran: `verify_migrations` 001→009 twice → OK.
- Fixtures are **synthetic** (FDC-shaped CSVs, INDB-style workbook); numbers in them are illustrative.
- **Not run:** real INDB ingest, real USDA ingest, `evals.resolve_coverage` (acceptance ≥ 90 %), `evals.nutrition_accuracy`
  baseline, `scripts.embed_foods` (no key/network), Supabase apply, v1 app smoke flows (repo not provided).
- **Unverified assumptions to check on the first real run:** (a) v1 `foods.sfa_*` are grams and `sodium_*` mg;
  (b) INDB composition sheet headers (use `--inspect`); (c) `food_ingredients.source_food_code` values equal the sheet codes;
  (d) `text.norm` equals the v1 normaliser used for `foods.name_norm` — if v1 has one, swap it in (`text.py`).

## Open issues / TODO for later phases
- Run the data jobs + both evals; paste the numbers into this handoff; if coverage < 90 %, add aliases (INDB `recipes_names.xlsx` already feeds `foods.aliases` in v1) before lowering the threshold.
- IFCT composition is not in the INDB repo; INDB ingredients whose codes are only in IFCT will report as `ingredients_without_composition` — those dishes still resolve through **published** INDB values.
- B3: expose `resolve_nutrition` as an action/tool over `NutritionResolver`; wrap long resolves in `resolve_dish` tasks.
- B4: combo composer uses `meal_templates` + `combo_rules`; verifier reuses `sanity_flags`.
- B6: insert `web_published` / `derived` rungs before `estimate`; set `upgrade_task_id`.
- Carried from B1: B0 offline test writes a mock `B0-facts.generated.md`; the attached `PHASE-B2.md` was the pre-B1 version — use `phases/PHASE-B2.md` from the pack (corrected Sarvam IDs, `app.domain.vocab`).

## How to run / verify this phase
```bash
cd backend && pip install -r requirements-b2.txt
python -m scripts.seed_rules --dsn "$DB"
python -m scripts.ingest_indb --dsn ...                     # existing v1 job, unchanged
python -m scripts.ingest_indb_graph --inspect path/to/US_fct.xlsx
python -m scripts.ingest_indb_graph --dsn "$DB" --fct path/US_fct.xlsx=indb_us_fct --fct path/UK_fct.xlsx=indb_uk_fct
python -m scripts.ingest_usda --dsn "$DB" --dir fdc/foundation --dir fdc/sr_legacy --dir fdc/fndds
python -m scripts.ingest_usda --dsn "$DB" --dir fdc/branded --branded --limit 50000      # optional
python -m evals.resolve_coverage --dsn "$DB" --report coverage.csv                        # acceptance ≥ 0.90
python -m evals.nutrition_accuracy --dsn "$DB"
SARVAM_API_KEY=... python -m scripts.embed_foods --dsn "$DB"                               # after s03 confirms 768
BITEME_TEST_DSN="$THROWAWAY" pytest -q tests
```
