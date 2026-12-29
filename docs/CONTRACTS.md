# BiteMe.ai — CONTRACTS (finalised in B1)

Authoritative list of shared interfaces. Every phase must obey it and append to it when it adds an interface.
Status markers: **[draft-B0]** proposed, not yet implemented · **[final-Bn]** implemented in phase n.

## 1. Router intents [final-B1]
Used by the router (heuristics → Decisions API `POST /v2/systemone` (Clef/Prism) if the router eval passes → sarvam-105b fallback with `reasoning_effort: null`) and by the eval set
`backend/spikes/s02_router_decisions.py::GOLDEN`.

| Intent | Meaning | Maps to action/tool (B3/B4) | Risk |
|---|---|---|---|
| recommend_home | what to cook/eat at home | recommend_meals(context=home) | read |
| recommend_eat_out | what to order from a menu / at a restaurant | recommend_meals(context=restaurant) | read |
| scan_menu | photograph/upload a menu | start_menu_review | read |
| make_it_fit | make a named dish fit goal/budget | make_it_fit | read |
| compare | compare two dishes | compare | read |
| what_if | effect of eating X on today | what_if | read |
| resolve_nutrition | calories/nutrients of a dish | resolve_nutrition | read |
| explain_dish | what a dish is / contains | explain_dish | read |
| draft_log | "I ate X" → draft (no write) | draft_log | read |
| confirm_log | confirm a pending draft | confirm_log | reversible_write |
| delete_meal | remove a logged meal | delete_meal (soft delete, undoable) | reversible_write |
| get_day | intake / remaining for a date | get_day | read |
| list_followups | pending follow-ups | list_followups | read |
| answer_followup | what I actually ate | answer_followup | reversible_write |
| dismiss_followup | skip a follow-up | dismiss_followup | reversible_write |
| recall | what did I eat in the past / at a place | recall | read |
| my_patterns | my habits | my_patterns | read |
| remember_preference | lasting preference / dislike / allergy | remember_preference | reversible_write |
| get_profile | goal, targets, profile | get_profile | read |
| update_goal | change goal / targets | update_goal | reversible_write |
| set_quiet_hours | reminder window | set_quiet_hours | reversible_write |
| navigate | open a screen | navigate (ui) | read |
| open_camera | open camera | open_camera (ui) | read |
| undo | undo last action | undo | reversible_write |
| choose_dish | "I'll have the second one" | choose_dish | reversible_write |
| forget_preference | drop a remembered fact | forget_preference | reversible_write |
| set_location | change location consent / city | set_location | reversible_write |
| delete_history | wipe history (irreversible) | delete_history | confirm_write |
| smalltalk | greeting / unrelated | template reply | read |

`confirm_write` is reserved for irreversible deletion (history/account wipe) — only `delete_history` (and the UI-only `delete_account_data`) use it.
`delete_meal` is a soft delete in v2, therefore reversible.

## 2. Vocabularies [final-B1]
Single source: **`backend/app/domain/vocab.py`** (`app.domain.models` re-exports `Provenance`). Every enum equals a DB CHECK; `tests/test_vocab_sql_static.py` (offline, parses SQL) and `tests/test_vocab_constraints.py` (live DB) fail on drift, and the live test also fails when a migration adds a CHECK that no enum maps.

| Enum | Values | DB column(s) |
|---|---|---|
| `ActionChannel` | `ui` · `voice` · `assistant` · `system` | action_log.channel |
| `ActionRisk` | `read` · `reversible_write` · `confirm_write` | action_log.risk |
| `Company` | `alone` · `family` · `friends` · `guests` · `colleagues` | meal_logs.company |
| `ConversationChannel` | `voice` · `text` | conversation_state.channel |
| `DayType` | `weekday` · `weekend` · `festival` | meal_logs.day_type |
| `Daypart` | `early_morning` · `morning` · `midday` · `afternoon` · `evening` · `late_night` | meal_logs.daypart |
| `EmbeddingEntity` | `food` · `ingredient` · `product` · `memory` | food_embeddings.entity_type |
| `FoodRole` | `main` · `carb_base` · `side` · `accompaniment` · `beverage` · `dessert` · `snack` · `ingredient` · `condiment` | foods.role |
| `FoodSource` | `indb` · `usda` · `web_published` · `derived` · `demo` · `estimate` · `user` | foods.source |
| `InteractionRole` | `user` · `assistant` · `tool` · `system` | interaction_log.role |
| `LicenceStatus` | `verified` · `pending` · `restricted` | nutrient_sources.licence_status |
| `LocationConsent` | `gps` · `ip_only` · `none` | profiles.location_consent |
| `LocationSource` | `gps` · `ip` · `profile` | user_locations.source |
| `MealChannel` | `cooked` · `ordered` · `eat_out` · `packaged` | meal_logs.channel |
| `MealLogSource` | `manual` · `voice` · `followup` · `reco` · `assistant` | meal_logs.source |
| `MemoryKind` | `stated` · `inferred` | user_memory.kind |
| `MemoryStatus` | `active` · `rejected` · `deleted` | user_memory.status |
| `MenuScanStatus` | `queued` · `classifying` · `reading` · `extracting` · `reviewing` · `matching` · `ranking` · `done` · `partially_done` · `failed` | menu_scans.status |
| `NutrientSourceKind` | `dataset` · `web_page` · `menu` · `brand_label` · `user` | nutrient_sources.kind |
| `OutboxKind` | `push` · `agent_call` · `analytics` · `reminder_schedule` · `webhook` | outbox.kind |
| `OutboxStatus` | `pending` · `sending` · `sent` · `failed` · `dead` | outbox.status |
| `PreferenceSubject` | `family` · `food` | preference_stats.subject_type |
| `Provenance` | `declared` · `indb` · `usda` · `web_published` · `derived` · `demo` · `estimate` · `user` | menu_items.provenance, reco_items.provenance, meal_log_items.provenance, nutrition_resolutions.provenance |
| `RecipeOrigin` | `indb` · `fndds` · `derived` · `user` | recipes.origin |
| `RecipeStatus` | `active` · `superseded` · `rejected` | recipes.status |
| `ResolutionStatus` | `provisional` · `final` | nutrition_resolutions.status |
| `Season` | `summer` · `monsoon` · `post_monsoon` · `winter` | meal_logs.season |
| `Slot` | `breakfast` · `lunch` · `snack` · `dinner` | home_picks_cache.slot |
| `StepStatus` | `pending` · `running` · `succeeded` · `failed` · `skipped` · `waiting_user` | ai_task_steps.status |
| `TaskKind` | `menu_review` · `menu_rank` · `home_reco` · `resolve_dish` · `voice_turn` · `assistant_turn` · `log_draft` · `followup_answer` · `precompute_picks` · `nightly_resolve` | ai_tasks.kind |
| `TaskStatus` | `queued` · `running` · `waiting_user` · `succeeded` · `partially_succeeded` · `failed` · `cancelled` | ai_tasks.status |
| `TrustedDomainCategory` | `brand` · `chain_menu` · `public_database` · `authority` · `recipe_publisher` | trusted_domains.category |
| `VegFlag` | `veg` · `nonveg` · `egg` · `unknown` | menu_items.veg_flag |

**Provenance meaning.** `declared` printed on menu/label · `indb` INDB recipe/ingredient · `usda` FoodData Central · `web_published` brand/chain page with numbers (cited URL) · `derived` AI-drafted recipe, numbers computed by code · `demo` seeded sample · `estimate` last-resort labelled estimate · `user` entered by the user.

## 3. Sarvam provider facts (from B0; fill "measured" from `docs/handoff/B0-facts.generated.md`)
| Capability | Contract the providers must use | Source |
|---|---|---|
| Chat | `POST /v2/chat/completions`; models `sarvam-105b` (128K ctx, reasoning on by default → set `reasoning_effort: null` on live path), `sarvam-105b-conversations` (32K ctx, reasoning always off); `stream`, `tools`, `response_format: json_schema` | docs: token-factory/chat-completions |
| Decisions (router) | `POST /v2/systemone`, models `clef`, `sarvam-prism`; question `type: choice` with ≤255 options; returns choice + confidence + probabilities | docs: token-factory/decisions-api |
| Embeddings | `POST /v2/embeddings`, model `embeddinggemma-2`, **768 dims**, unit length; prefixes required: docs `title: none \| text: `, queries `task: search result \| query: ` | docs: models/embeddinggemma-2 |
| STT streaming | `wss /speech-to-text-realtime/ws`, model `saaras:v4`, `language_code=auto`, `encoding=linear16`, `sample_rate` 8000/16000 only, client msg `{"event":"audio_input","audio":b64}`; partial + final transcript events | docs: speech-to-text/realtime-streaming |
| TTS streaming | `wss /text-to-speech/ws?model=bulbul:v4-flash&send_completion_event=true`; `config`(language_code, speaker persona id) → `text` → `flush`; audio base64 messages; idle close 60 s (send `ping`); v4 personas `name_lang_style` (e.g. `simran_en_customer`); **[B7] the language tag is not a restriction — any persona speaks any supported `language_code`; since the 23 Dec 2026 changelog v4-flash has Malayalam/Odia voices (Odia IDs use `or`, code `od-IN`), so `bulbul:v3` is no longer needed** (docs, not live-tested) | docs: text-to-speech/web-socket |
| Menu extraction | `POST /doc-ai/v1/job/extract` (file, schema JSON string, output_format=json, mode basic\|advanced, `Idempotency-Key`); poll `/status` until completed\|partially_completed\|failed\|rejected; `/results` → result + annotations (confidence, sources) ; **multi-file job = one merged result → one job per page** | docs: doc-ai/job/extract |
| Nutrition research agent | Managed Agents REST base `https://chat.sarvamclaw.sarvam.ai`; builtin `web_search.allowed_domains`; **function tools are executed by our worker** (turn pauses with `data-function-call-request`; submit all results once); `function_timeout_seconds` | docs: managed-agents/features/function-tools |

## 4. Wire contracts [final-B1]
Python mirror: **`backend/app/domain/contracts.py`** (Pydantic v2). Frontend types must be generated from / kept equal to it.

### 4.1 Event envelope
```json
{"v": 1, "task_id": "uuid", "seq": 7, "type": "card", "ts": "2026-12-28T12:00:00Z", "data": {}}
```
- SSE (`GET /api/tasks/{task_id}/events`): `id: <seq>`, `event: <type>`, `data: <envelope>`. Reconnect with `Last-Event-ID` → server replays `seq > id` from `ai_task_events` (`TaskRepo.events_since`).
- `seq` starts at 1 and is gap-free per task (`TaskRepo.append_event` assigns it under a task row lock).
- The same envelope travels on `WS /api/voice/stream` as JSON text frames; audio travels as binary frames.

| Type | Channel | `data` |
|---|---|---|
| `task.started` | SSE + voice WS | `{kind}` |
| `step.started` | SSE + voice WS | `{step_no, name}` |
| `step.finished` | SSE + voice WS | `{step_no, name, output_ref?}` |
| `step.failed` | SSE + voice WS | `{step_no, name, error:{code,message,retryable}}` |
| `ack` | SSE + voice WS | `{text, audio_clip_id?}` |
| `tool.started` | SSE + voice WS | `{tool, call_id}` |
| `tool.finished` | SSE + voice WS | `{tool, call_id, ok}` |
| `card` | SSE + voice WS | `{card: <4.2 payload>, provisional?: true, step_no?}` — provisional (live, pre-checkpoint) cards carry no ids; the checkpointed card replaces them [B4] |
| `text.delta` | SSE + voice WS | `{text, step_no?}` — model-streamed deltas carry `step_no`; if that step re-runs after a crash, clients REPLACE text with that step_no [B4] |
| `value.upgraded` | SSE + voice WS | `{resolution_id, nutrition: <4.3>}` |
| `waiting_user` | SSE + voice WS | `{reason, card?}` |
| `task.finished` | SSE + voice WS | `{status: succeeded|partially_succeeded, result_ref?}` |
| `task.failed` | SSE + voice WS | `{error:{code,message,retryable}}` |
| `caption.partial` | voice WS | `{text, lang?}` |
| `caption.final` | voice WS | `{text, lang, confidence}` |
| `tts.start` | voice WS | `{utterance_id, text}` |
| `tts.end` | voice WS | `{utterance_id, interrupted}` |
| `barge_in` | voice WS | `{} (client → server)` |
| `ui.navigate` | voice WS + assistant SSE [B4] | `{screen, params?}` (`screen='camera'` for open_camera) |
| `ui.highlight` | voice WS | `{target_id}` |
| `voice.ready` | voice WS | [B7] `{session_id, conversation_id, language, auto_language, sample_rate, input:'pcm_s16le', audio_format, stt, tts, speaker}` — reply to `start` |
| `voice.error` | voice WS | [B7] `{code, message?}` — `bad_message` · `unknown_message` · `stt_unavailable` · `stt_connect_failed` · `stt_error` · `turn_failed` · **[B9]** `rate_limited` (+ `retry_after_s`; the utterance is dropped); the session stays open |
| `voice.trace` | voice WS | [B7] per-turn latency + routing trace (§11.4); also stored as `interaction_log` kind `voice_trace` |

### 4.2 Card payloads (discriminator `card`)
| Card | Required fields | Notes |
|---|---|---|
| `reco_list` | kind (restaurant\|home), headline, items[`reco_item`] | items already ordered: **anchor first** if the user named a dish, else best → better → good; `excluded[]`, `disclaimers[]` optional |
| `reco_item` | title, tier, rank, components[≥1], nutrition | **combo** (e.g. dal + rice + salad); `components[].role` ∈ `FoodRole`; `is_anchor`, `reasons[]`, `tweaks[]`; **[B8]** `source_chip?` (place-aware chip of the combo) |
| `menu_items_review` | scan_id, pages[{page_no,status,error?}], items[] | per-field `confidence`, `low_confidence_fields[]`; `provisional=true` while pages are still being read (B5: one provisional card per finished page; fast-path cards carry `source:'fast_path'`); page `status` ∈ done · failed · pending · not_menu [B5]; items may carry `menu_item_id`, `description`, `source_location` [B5] |
| `day_summary` | local_date, totals, targets, remaining | `meals[]` optional |
| `log_draft` | draft_id, items[{name, servings, quantity_g?, nutrition}] | a draft is **not** a log; `confirm_log` writes it |
| `followup` | reminder_id, prompt | `chosen?`, `choices[]` |
| `source_chip` | provenance, label, sources[] | e.g. "INDB · Based on India sources"; **[B8]** `place?` = the shared region level named in the label (§12.2); mixed combos name each source ("USDA + BiteMe demo catalog") |
| `undo` | action_id, label, expires_at | shown after every `reversible_write` |
| `confirm` [B4] | task_id, action, prompt | `args{}`; an assistant turn parked on a `confirm_write` call. Confirm = `POST /api/tasks/{task_id}/resume {"input":{"confirmed":true}}`; Cancel = `POST …/cancel` |

### 4.3 Nutrition object
```json
{"kcal": 455, "protein_g": 17.2, "carbs_g": 62, "fat_g": 14.1, "fibre_g": 9.0, "sugar_g": 4.1, "sodium_mg": 780, "sfa_g": 3.2,
 "range": {"kcal": [410, 500]}, "provenance": "derived", "confidence": 0.72, "status": "provisional",
 "sources": [{"source_id": 1, "title": "Indian Nutrient Databank", "url": "https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-", "attribution": "Indian Nutrient Databank (INDB)"}],
 "portion": "1 plate (350 g)", "resolution_id": 42}
```
- `kcal` required; other nutrients nullable (unknown ≠ 0). All ≥ 0. `range` lo ≤ hi.
- Every provenance except `user`, `demo`, `estimate` **must** have ≥ 1 source (enforced in `Nutrition` and `FoodGraphRepo.put_resolution`).
- `status=provisional` values may be replaced in place by a `value.upgraded` event; a `final` resolution is never downgraded.

### 4.4 Action Registry
Risk policy: `read` executes immediately · `reversible_write` executes, logs to `action_log` with `undo_payload`, shows an `undo` card (undo window default 10 s in UI; DB keeps `undo_expires_at`, repo default 30 s to cover voice round-trips) · `confirm_write` asks for explicit confirmation — **irreversible deletion only**. Every write carries a client idempotency key (`action_log` unique per user).

| Action | Risk | Args | Inverse (undo) | UI-only |
|---|---|---|---|---|
| `recommend_meals` | read | context: home|restaurant, anchor: str?, slot: Slot?, constraints: obj? | — |  |
| `make_it_fit` | read | dish: str | — |  |
| `compare` | read | a: str, b: str | — |  |
| `what_if` | read | items: list[str] | — |  |
| `resolve_nutrition` | read | dish: str, portion: str?, place: str? | — |  |
| `explain_dish` | read | dish: str | — |  |
| `start_menu_review` | read | images: list[upload]?, text: str?, restaurant_name: str?, slot: Slot? | — |  |
| `verify_menu` | read | scan_id: uuid, items: list[MenuItemReview], draft: bool? [B5] | — |  |
| `draft_log` | read | text: str, slot: Slot?, local_date: date? | — |  |
| `choose_dish` | reversible_write | session_id: uuid, reco_item_id: uuid | clear the choice on the follow-up reminder |  |
| `confirm_log` | reversible_write | draft_id: str, context: MealContext? [B8: {channel?, company?, occasion?}] | soft-delete the created meal (deleted_at=now) |  |
| `delete_meal` | reversible_write | meal_id: uuid | restore the meal (deleted_at=null) and rebuild habits |  |
| `get_day` | read | date: date? | — |  |
| `list_followups` | read | — | — |  |
| `answer_followup` | reversible_write | reminder_id: uuid, items: list | soft-delete the created meal and reopen the reminder (answered→sent) |  |
| `dismiss_followup` | reversible_write | reminder_id: uuid | reopen the reminder (dismissed→sent) |  |
| `recall` | read | query: str | — |  |
| `my_patterns` | read | context: str? | — |  |
| `remember_preference` | reversible_write | fact: str | restore previous user_memory value or remove the fact |  |
| `forget_preference` | reversible_write | memory_id: uuid | restore the fact |  |
| `get_profile` | read | — | — |  |
| `update_goal` | reversible_write | type: goal type?, targets: obj? | reactivate the previous goal/targets |  |
| `set_quiet_hours` | reversible_write | start: time, end: time | restore previous quiet hours |  |
| `set_location` | reversible_write | consent: LocationConsent, city: str? | restore previous location/consent |  |
| `navigate` | read | screen: str, params: obj? | — | yes |
| `open_camera` | read | — | — | yes |
| `undo` | reversible_write | action_id: uuid? | (undo is itself not undoable; redo by repeating the action) |  |
| `delete_history` | confirm_write | before: date? | — |  |
| `delete_account_data` | confirm_write | — | — |  |

### 4.5 Routes
v2 routes stay and become thin wrappers over actions. v3 additions:

| Method | Path |
|---|---|
| POST | `/api/assistant/turn` |
| WS | `/api/voice/stream` |
| GET | `/api/voice/acks/{clip_id}` [B7] |
| GET | `/api/tasks/active` |
| GET | `/api/tasks/{task_id}` |
| GET | `/api/tasks/{task_id}/events` |
| POST | `/api/tasks/{task_id}/resume` |
| POST | `/api/tasks/{task_id}/cancel` |
| GET | `/api/actions` |
| POST | `/api/actions/{name}` |
| POST | `/api/actions/{action_id}/undo` |
| GET | `/api/memory` |
| PUT | `/api/memory/{memory_id}` |
| DELETE | `/api/memory/{memory_id}` |
| GET | `/api/home-picks` |
| PUT | `/api/me/location` |

**[B9]** Every HTTP response carries `X-Request-Id` (echoes a sane incoming one). AI routes may answer **429** `{error:{code:'rate_limited', message, retryable:true, details:{bucket, limit, window_s, retry_after_s}}}` + `Retry-After` (§13.1). WS close code **4429** = voice session rate limited.

There is **no** `/internal/agent-tools/*` route: Managed Agents function tools run inside our `resolve_dish` worker (B0 finding, merged in B1).

## 5. Repositories [final-B1]
Synchronous psycopg 3, connection injected (`row_factory=dict_row`); repos never commit — callers own the transaction.

| Repo (`app/db/repos/`) | Tables | Key methods |
|---|---|---|
| `TaskRepo` (tasks.py) | ai_tasks, ai_task_steps, ai_task_events | create (idempotent), claim (`FOR UPDATE SKIP LOCKED`, lease, reclaims expired leases), heartbeat, advance_cursor, start_step (skips succeeded step with same input_hash), finish_step, set_external_ref, retry_later, set_status (terminal guard), resume, cancel, list_active, append_event, events_since, reap_exhausted, reap_exhausted_ids (B3), purge_expired |
| `OutboxRepo` (outbox.py) | outbox | enqueue (dedupe_key), claim_due, mark_sent, mark_failed (→ dead) |
| `ActionLogRepo` (action_log.py) | action_log | record (returns `(row, created)`), complete (B3: result + undo payload + expiry from now), set_result, get, last_undoable, claim_undo (atomic, once), recent |
| `MemoryRepo` (memory.py) | conversation_state, interaction_log, user_memory | get_or_create_conversation, update_working (merge; `None` removes key), log_interaction, recent_interactions, list_facts, get_fact, upsert_fact (returns previous for undo; never re-asserts a rejected inferred fact), set_fact_status |
| `FoodGraphRepo` (food_graph.py) | nutrient_sources, foods, ingredients, ingredient_nutrients, recipes, recipe_ingredients, nutrition_resolutions, food_embeddings, trusted_domains, nutrition_rules | dataset_source, upsert_web_source, is_trusted_domain, find_food_exact, foods_by_family, active_recipe (indb > fndds > user > derived), save_recipe (versioned), ingredient_by_name, ingredient_nutrients, get/put_resolution, upsert_embedding, search_embeddings (009 index), active_rule |
| `ContextRepo` (context.py) | profiles.location_consent, user_locations, preference_stats, home_picks_cache | **[B8]** invalidate_home_picks now EXPIRES rows (stale picks stay servable); set_consent (`none` deletes location), upsert_location (2-dp rounding), get_location, replace_preferences, top_preferences (min evidence 3), get/put/invalidate_home_picks; `region_key()` helper |


## 6. Nutrition knowledge base & resolver [final-B2]

### 6.1 Resolver API (`app/services/nutrition/resolver.py`)
```python
NutritionResolver(conn, *, rules=None, reranker=None, embedder=None)
  .resolve(dish, portion=None, place=None, region_key=None, *, declared=None, use_cache=True, persist=True) -> Resolution
Resolution(nutrition: Nutrition, rung, food_id?, product_id?, recipe_id?, resolution_id?, portion?, chain, match_score?, from_cache)
```
- **Ladder:** `cache → declared → product → dish (published values → computed from active recipe) → estimate`. **B6:** no new rungs were needed — a code-verified `web_published` panel is stored as a `products` row (product rung) and a `derived` recipe as a `foods`+`recipes` row (dish/recipe rung); see §10.
- **rung** ∈ `cache | declared | product | indb | usda | recipe | estimate`.
- **Match acceptance:** RapidFuzz token-sort ≥ **0.84** against name + aliases (same as v1 `best_match`). Below that, a dish is *not* matched — a near neighbour's numbers are never borrowed (anchor rule).
- **Embeddings** (optional `embedder`) only choose the **family prior** for an unmatched dish; they never supply numbers.
- **declared:** `{"kcal": 520, ..., "source": {"title": "...", "url": "..."}}`. Missing macros are scaled from the matched reference and listed in the chain (`scaled_from_reference`).
- **Cache key:** `sha256(norm(dish) | norm(portion) | norm(place) | upper(region_key) | rules_version)`; `rules_version` changes when any active `nutrition_rules` version changes.
- **Persisted** to `nutrition_resolutions` (status `provisional` only for `estimate`). **B6:** `NutritionResolver(…, on_provisional=hook)`; `.compute(dish, portion, place, region_key) -> Resolution` (ladder without cache/persist); `.persist(key_hash, query, res, upgrade_task_id=)`; `Resolution.upgrade = {task_id, events_url, status:'researching'} | None`; `upgrade_task_id` links a provisional row to its research task (§10).

### 6.2 `provenance_chain` entries
`{"rung": "declared|product|dish|semantic_family|estimate", "result": "hit|none|computed|no_values|matched_without_values|error", ...}` — extra keys per rung: `score`, `best`, `food_id`, `product_id`, `recipe_id`, `coverage`, `ingredient_sources`, `family`, `rules_version`, `scaled_from_reference`.

### 6.3 Deterministic building blocks
| Module | Function | Contract |
|---|---|---|
| `classify.py` | `classify(name, category?) -> DishClass(family, role, cuisine, rule_keyword)` | rules in `data/rules/classification_v1.json`; first rule wins |
| `portions.py` | `parse_portion(text, *, family, rules, serving_g?, serving_desc?) -> Portion(grams, quantity, unit, label, assumed)` | `"200 g"`, `"1.5 cups"`, `"2 rotis"`, `"half plate"`, `""` = 1 serving |
| `compute.py` | `compute_lines([Line]) -> Computed(totals, lo, hi, raw_weight_g, mapped_weight_g, unmapped, sources, coverage)` | Σ grams × per_100g/100 × retention; range from alternative sources + mapping doubt |
| `compute.py` | `per_portion(c, portion_g, servings, cooked_weight_g, yield_factor)` | cooked weight = `cooked_weight_g` or raw × yield |
| `compute.py` | `SOURCE_PRECEDENCE` | `ifct > indb > usda_foundation > usda_sr_legacy > indb_us_fct > indb_uk_fct > usda_fndds > usda_branded` |
| `rules.py` | `load_rules(conn?)`, `rules_version(rules)` | DB active rows override bundled v1 JSON per key |

A computed recipe value is used only when ≥ **85 %** of raw grams have composition data.

### 6.4 `nutrition_rules` keys (v1, `data/rules/nutrition_rules_v1.json`)
`density_bounds` (kcal/100 g `[min, typical, max]` per family) · `portion_standards` (g per unit per family) · `macro_priors` (`[p, c, f]` energy shares, estimates only) · `yield_factors` · `combo_rules` (`required_any`, `never_alone`, `never_recommend`, `max_components`) · `uncertainty` (relative half-width per provenance). Heuristic priors — review before launch.

### 6.5 Data jobs and evals
| Command | Does |
|---|---|
| `python -m scripts.seed_rules --dsn` | nutrition_rules v1 (active) + 36 meal_templates (24 Indian, 12 global) |
| `python -m scripts.ingest_indb_graph --dsn [--fct PATH=code] [--map field=Header] [--inspect PATH]` | after v1 `ingest_indb`: classify INDB foods, build ingredients + `recipes(origin='indb')`, load composition sheets |
| `python -m scripts.ingest_usda --dsn --dir … [--branded] [--limit]` | FDC CSV bundles → ingredients / FNDDS foods + recipes / branded products |
| `python -m scripts.embed_foods --dsn` | EmbeddingGemma 2 batch for foods + ingredients (only changed content; checkpoint per batch) |
| `python -m evals.resolve_coverage --dsn` | acceptance: share of `evals/dishes_200.txt` resolved without estimate → `eval_runs` |
| `python -m evals.nutrition_accuracy --dsn` | hold-out 100 INDB + 50 FNDDS: kcal/100 g MAPE (yield calibrated on the rest) + macro-share MAE → `eval_runs` |

## 7. Runtime: tasks, actions, outbox, resilience [final-B3]

### 7.1 Task runner (`app/tasks/runner.py`)
```python
TaskDef(kind, steps: (input) -> [StepDef], finish?: (input, outputs) -> result, max_attempts=3,
        resume_keys: frozenset[str] = {}, on_failed?: (conn, task, error) -> None)
StepDef(name, fn: (StepContext) -> output, key?: (input) -> any, optional=False)
StepContext: task, input, outputs{name: output}, step_no, step_name, conn, services, emit(type, data), set_external_ref(ref),
             emit_live(type, data)   # B4: own autocommit connection, adds step_no; for streamed text / provisional cards
TaskRunner(factory, services=, worker_id=, lease_seconds=30, heartbeat_seconds=10)
  .start(conn, kind=, user_id=, input=, idempotency_key=)   # static; key scoped "<user>:<kind>:<key>"; appends task.started
  .work_once(kinds) / .run_forever(stop, poll) / .run_inline(conn, task) / .run(task_row)
resume_task(conn, task_id, user_id, extra_input) · cancel_task(conn, task_id, user_id)   # caller commits
```
- **Early stop [B4]:** a step output `{"__stop__": true, …}` (`runner.STOP`) ends the step list after its checkpoint (re-runs stop at the same place). `steps()` may therefore return an upper bound (assistant_turn: max 6 model steps).
- **Checkpoint = one transaction:** step DB writes + `finish_step` + `advance_cursor` + events + outbox rows. Ownership (`status='running' and locked_by=worker`, row-locked) is re-checked before each checkpoint; a worker that lost its lease or was cancelled rolls back.
- **Skip rule:** `input_hash = sha256(prev_hash | name | canonical(key(input)))`; a `succeeded` step with the same hash is skipped and its stored output reused. Changing an early key re-runs every later step.
- **Outcomes:** `WaitForUser(reason, card?, output?)` → step + task `waiting_user`, event `waiting_user {reason, card?}`. Retryable error (`ProviderError.retryable`, `TimeoutError`, `ConnectionError`, `psycopg.OperationalError`, `RetryableStepError`) → `retry_later` with backoff `min(300, 2·2^(attempts-1))` s until `max_attempts`. Other errors (`PermanentStepError(code, msg)` or unexpected) → `failed` + `task.failed` + `on_failed`. Optional step given up on → step `skipped` (not retried on resume), task ends `partially_succeeded`, `result.failed_steps`.
- **Error object:** `{code, message, retryable}`; codes: `provider_unavailable`, `retryable`, `internal`, `lease_expired`, `cancelled`, or the `PermanentStepError` code.
- **Resume:** only `resume_keys` are merged into `input` (`menu_review`: `edits`). Cancel appends `task.failed {error.code='cancelled'}`.
- **menu_review was rebuilt in B5** — see §9.2 (the B3 description below is the `reader='ocr'` path).
- **B6 kinds:** `resolve_dish` (system-owned, `check → research → publish`) and `nightly_resolve` (`enqueue`) — §10.2.
- **Kinds implemented in B3:** `log_draft` (parse → resolve; `draft_id` = task id; result `{card: LogDraftCard}`) and `menu_review` (`read_page_N` per image, optional | `read_text` → `review` (waiting_user with `MenuItemsReviewCard`) → `match` (resolver; printed kcal → `declared`) → `rank` → result `{scan_id, items, ranked}`; `menu_scans.status` follows `reading → reviewing → matching → ranking → done | failed`).

### 7.2 SSE (`GET /api/tasks/{task_id}/events`)
Replays `seq > max(Last-Event-ID, ?after)` then follows live. Starts with `retry: 1500`; `: ping` every 15 s. The stream **ends** when the task is terminal or `waiting_user` and all events are sent, or after `BITEME_SSE_MAX_SECONDS` (120) — reconnecting with `Last-Event-ID` loses and duplicates nothing. `GET /api/tasks/active` returns `{tasks: [{task_id, kind, status, cursor, step{no,name,status}, error, updated_at, last_seq, waiting?{reason, card}, result?}]}` (resume cards). `POST …/resume` body `{"input": {...}}`; 409 `{code: not_resumable|not_cancellable, status}`.
- **B6 shared research tasks:** `GET /api/tasks/{id}` and `…/events` also return a `resolve_dish` task with `user_id NULL` to any signed-in user (`TaskRepo.get_visible`); resume/cancel stay owner-only (404 for others). Such tasks never appear in `/api/tasks/active`.

### 7.3 Actions over HTTP
- `POST /api/actions/{name}` — body = args object. Headers: `Idempotency-Key` (required for writes, ≤ 200 chars), `X-Action-Channel: ui|voice|assistant` (default ui), `X-Confirm: true` (confirm_write only).
- Response `{name, risk, action_id|null, result, undo: UndoCard|null, replayed}`. Same key + same action + same args → stored result, `replayed: true`, no side effects. Same key + different request → 409 `idempotency_conflict`.
- `POST /api/actions/{action_id}/undo` = action `undo {action_id}`; default key `undo:<action_id>` (double tap replays). `undo {}` (voice "undo that") undoes the newest undoable action.
- Errors `{"error": {code, message, details?}}`: 404 `unknown_action|not_found`, 422 `invalid_args|invalid`, 400 `idempotency_key_required|bad_channel`, 409 `needs_confirmation` (details: action, args; message = prompt) `|idempotency_conflict|undo_unavailable` (details.reason: already undone / not undoable / undo window expired) `|draft_already_logged|draft_not_ready|followup_closed|not_waiting_for_review|goal_type_required|targets_required`, 403 `forbidden_path`, 501 `not_implemented` (details.phase).
- `GET /api/actions` → JSON-schema tool list (`tool_schemas()`), consumed by the B4 router.
- Undo window: DB `BITEME_UNDO_SECONDS` (default 30, starts when the action completes); UI toast 10 s.
- Implemented in B3: draft_log, confirm_log, delete_meal, get_day, list_followups, choose_dish, answer_followup, dismiss_followup, get_profile, update_goal, set_quiet_hours, resolve_nutrition, start_menu_review, verify_menu, navigate, open_camera, undo, delete_history. **B4 implemented:** recommend_meals, make_it_fit, compare, what_if, explain_dish (§8.4). **B8 implemented:** recall, my_patterns, remember_preference, forget_preference, set_location (§12). Typed but 501: delete_account_data — earmarked for B9 here, but PHASE-B9 does not scope it and it needs v1's auth-user deletion (Supabase Admin API); still 501 after B9, see HANDOFF-B9 *Open issues*.
- Meal items are stored with `servings = 1` and `nutrition` = totals for the logged portion (`quantity_g`); every item's nutrition is validated against §4.3 before insert. `meal_logs.source` from channel: ui→manual, voice→voice, assistant→assistant; follow-up answers → followup. `meal_logs.action_id` = the action_log id.

### 7.4 Outbox
`run_dispatch_cycle(factory, senders)`: due reminders → `sent` (+ `push` outbox row, dedupe `push:reminder:<id>`, deep link `/today?log=<id>`) → claim due rows for kinds with a sender → send outside a transaction → `sent` / `pending` with backoff `min(3600, 30·2^(attempts-1))` s / `dead` (PermanentSendError or 5 attempts) → `reap_exhausted_ids` (+ `task.failed lease_expired`) → `purge_expired`. Delivery is at-least-once. Senders: `push` (`push_client.send(subscription, payload)`; 404/410 deletes the subscription), `analytics` (`{event: habits_rebuild}` → `habit_rebuild(conn, user_id)`; enqueued after every intake change, dedupe per user-minute). Kinds without a sender stay pending (`agent_call` unused — B6 runs the agent inside the `resolve_dish` worker; webhook unused). **B6:** `run_dispatch_cycle(factory, senders, services=)` also starts the day's `nightly_resolve` task (`stats.nightly_task`). **B9:** each cycle may run retention (`stats.retention`, §13.5).

### 7.5 Provider resilience (`app/providers/resilience.py`)
`guarded(provider, fn, *args, timeout=None)` = circuit breaker + timeout. Breaker: 5 consecutive provider failures (timeout, connection error, HTTP 429/5xx) → open for 30 s → one half-open probe. Policies (timeout s / threshold / reset s): sarvam_chat 25, sarvam_router 1/3/30 [B4], sarvam_stt 15, sarvam_tts 10, sarvam_translate 10, sarvam_embeddings 10, sarvam_doc_ai 60/3/60, supabase_storage 20 [B5], sarvam_managed_agent 60/3/60, menu_ocr 45/3/60, web_search 10, web_push 10/10/60, web_fetch 10/5/60 [B6], ip_geo 3/3/60 [B8]. `CircuitOpen`/`ProviderTimeout` are retryable `ProviderError`s. **[B9]** Streams: `guarded_iter` / `async_guard`; STT/TTS/embeddings/Managed Agents now behind their breakers; `__cause__`-chain classification; state changes logged (§13.4).


## 8. Live harness and recommendations v3 [final-B4]

### 8.1 Tools (`app/assistant/tools.py`)
```python
class Tool(Protocol): name; input_model; output_model; risk: read|reversible_write|confirm_write; idempotent; timeout_ms
    def run(ctx: ToolContext, args: dict) -> ToolResult
ToolContext(user_id, task_id, step_no, call_id, factory, executor, locale, memory{working, facts}, deadline, confirmed)
ToolResult(tool, call_id, ok, data?, error?{code,message,retryable,status?}, needs_confirmation?{prompt,action,args},
           cards[], ui[], action_id?, latency_ms)
ActionTool(name)        # the only Tool implementation: ActionExecutor.execute(channel='assistant')
tool_names() · get_tool(name) -> ActionTool|None · openai_tools(names?) -> OpenAI `tools` list
```
- Catalogue = v3.1 §2.4 groups (+ `choose_dish`, `set_location`, `delete_history`, `delete_account_data`, `forget_preference`); only **implemented** actions are exposed; agent-facing internal tools (`lookup_indb`, …) never are.
- Write idempotency key: `asst:<task_id>:<call_id>`. Each call runs on its own connection and commits (parallel-safe). Timeouts per tool (`TIMEOUT_MS`, default 2.5 s; recommend 6 s, draft_log 8 s), capped by the turn deadline (`BITEME_TURN_BUDGET_SECONDS`, 25).
- `confirm_write` is never confirmed by the model: `NeedsConfirmation` → `needs_confirmation` → turn parks (`waiting_user` + `confirm` card).

### 8.2 Router (`app/assistant/router.py`)
`Router(decisions=None, mode=BITEME_ROUTER_MODE).route(text, working) -> Route{intent, confidence, source: heuristic|decisions|none, tool?, args{}, fast, reply?, hints{}}`.
Heuristics first (fast path when confidence ≥ 0.85 and all required args extracted). `mode=decisions` (Decisions API `POST /v2/systemone`, `BITEME_ROUTER_MODEL` clef|sarvam-prism) only for `unknown` text; promotes slot-free intents (get_day, list_followups, get_profile, open_camera, undo, scan_menu→open_camera) at confidence ≥ 0.85; other intents become orchestrator hints. Router errors never block a turn. The "105B fallback" is the orchestrator.

### 8.3 Assistant turn (`POST /api/assistant/turn`, task kind `assistant_turn`)
- Body `{text(1..1000), conversation_id?, language?='en-IN', stream?=true}`; header `Idempotency-Key?` (1–200). Response: SSE of the task's events from seq 1 (same format as §7.2) with headers `X-Task-Id`, `X-Conversation-Id`; `stream:false` → `{task_id, conversation_id, events_url, route}`.
- Event order: `task.started` → `ack {text}` (committed with the task row; omitted for smalltalk) → per tool `tool.started` (live) → `tool.finished {ok}` + `card`* + `ui.navigate`* (checkpoint) → `text.delta`* → `task.finished` | `waiting_user {reason:'needs_confirmation', card: confirm}`.
- Task input `{text, conversation_id, language, channel:'text', route, confirmed?}`; resume key **`confirmed`** only; step keys exclude it (resume re-runs only the parked tools step).
- Steps: fast `open → tool_1 → reply`; orchestrated `open → (model_i → tools_i)×≤6 → reply`. `model_i` with no tool calls finalizes and stops. Models: `sarvam-105b-conversations` (`BITEME_TURN_MODEL`); first step of planning intents (make_it_fit, what_if, compare, recommend_eat_out) and compaction on `sarvam-105b` (`BITEME_PLAN_MODEL`, `reasoning_effort: null`). ≤ 4 parallel calls per step.
- Result `{text, cards[], route, conversation_id, trace[{step, model, usage, latency_ms, ttft_ms} | {tool, ok, latency_ms}], degraded, partial}`.
- Memory: `interaction_log` rows per turn: user `utterance`, tool `tool_call` (one per call), assistant `reply {text, cards[types]}`. `conversation_state.working` keys: `last_reco{session_id, items[{rank,title,reco_item_id}]}`, `open_draft_id` (cleared by confirm_log), `last_meal_id`, `last_action_id`, `compacted_upto`. Compaction when history > `BITEME_COMPACT_CHARS` (12000) chars: older turns → `conversation_state.summary` (fallback: truncation), last 8 interactions kept verbatim.
- No chat model configured / provider error → `degraded: true` reply (task still `succeeded`). Six model steps without an answer → template from the last good tool + clarifying question, `partial: true`.

### 8.4 Recommendation actions and tasks
| Action | Args | Result |
|---|---|---|
| `recommend_meals` (read) | `context: home\|restaurant`, `anchor?`, `slot?`, `constraints?{scan_id?…}` | `{card: reco_list, context, anchor_status: null\|shown\|excluded\|not_a_meal\|not_on_menu, verifier{removed[], flags{}, rearranged, critic_used}}`; restaurant needs a finished menu_review (`constraints.scan_id`) else 409 `menu_not_ready`. `Prefer: respond-async` → `{task_id, status, events_url}` (kind `home_reco`/`menu_rank`). |
| `make_it_fit` (read) | `dish` | `{dish, fits, budget_kcal, original: reco_item, adjusted: reco_item\|null, changes[]}` |
| `compare` (read) | `a, b` | `{items[{dish, nutrition, score, reasons, fits_budget, excluded_reason, card: source_chip}], better\|null, budget_kcal, slot}` (`better=null` when within 0.02) |
| `what_if` (read) | `items[str]` | `{items[], added: Nutrition, totals_after, remaining_after, over_targets[], slot_budget_kcal, fits_slot}` |
| `explain_dish` (read) | `dish` | `{dish, family, role, cuisine, ingredients[{name, grams}], ingredients_source, nutrition, card: source_chip, fits_your_diet, diet_note, recipe_known}` |
- `recommend_meals` persists `reco_sessions` (+ `envelope` = the list card) and `reco_items` (components, sources, nutrition_range) — it is a "read" in risk terms (no user-data change, no undo).
- Tasks `home_reco` / `menu_rank`: one step `recommend`; live `ack {text: context chip}` and provisional `card {reco_item}` events, then the final `card {reco_list}` at the checkpoint; result = the action result.
- `menu_review.rank` default = `services.reco.service.menu_ranker` → result `{items, ranked: true, card, session_id}`.
- Ordering: anchor (named dish) first → same-family variants → others by tier best → better → good; no anchor → best → better → good. `best` requires kcal ≤ slot budget × 1.05. Non-meal anchors (beverage, snack-only) are paired with a primary. An anchor excluded by diet/allergy yields same-family variants first and `anchor_status='excluded'`.
- Location priors **[B8 — replaced, see §12.2]**: `region_key` from the location service (GPS → IP → profile); graded `region_fit` (state 1.0 · same country 0.5 · else 0) with weight 0.10; "popular where you are" only at state level. `context_fit` implemented (§12.4), weight 0.08.

### 8.5 Verifier (`app/services/reco/verifier.py`) and critic
`verify(combos, ctx, rules, *, anchor_requested, critic=None) -> Verdict{kept, removed[{title, reason}], flags{i: [str]}, rearranged, critic_used}`.
Hard (removed / re-arranged): R1 combo, R2 ordering, R3 diet/allergen (re-checked per component; allergens by words **and** families, B4), R5 provenance. Soft: R4 plausibility (Atwater ±12 %, family density bounds) → `tweaks`. Critic (`services["reco_critic"]`, `make_critic(chat)`: sarvam-105b, `response_format.json_schema` strict `{decisions[{index, action: keep|drop, note}]}`) runs only when flags exist; it can never drop the anchor; notes with digits are discarded; any failure → rules-only. Enabled when a chat model exists and `BITEME_RECO_CRITIC` ≠ 0.

### 8.6 Golden suite
`python -m evals.reco_rules --dsn $DB [--no-record] [--verbose]` — 60 prompts (combo 16, anchor 20, diet 14, location 10) on the SYNTHETIC demo catalog; checks are independent of the verifier; writes `eval_runs(suite='reco_rules', model='rules-only (no LLM)', prompt_version='b4.1', agent_version='reco_v3')`.

## 9. Menu scan on Document AI Extract [final-B5]

### 9.1 Provider (`app/providers/sarvam_docai.py`)
`SarvamDocAI(api_key?, base?, mode=BITEME_DOCAI_MODE|'basic').submit_extract(bytes, filename, idempotency_key) -> job_id · status(job_id) -> str · results(job_id) -> {result, annotations} · wait(job_id, max_seconds) -> last status`.
- `POST /doc-ai/v1/job/extract` multipart `file`, `schema` (= `MENU_SCHEMA`, version `SCHEMA_VERSION='menu_v1'`), `output_format=json`, `mode`; header `Idempotency-Key = "{task_id}:{page_no}"`. **One job per page.** Poll `/status` (0.5 → 3 s backoff) until `completed | partially_completed | failed | rejected`; `/results`.
- Errors: 429/5xx/timeouts → retryable `ProviderError` (breaker `sarvam_doc_ai`); other 4xx → `DocAIRejected` (permanent → page falls back). Polling only (no webhook).
- `default_docai()` → client when `SARVAM_API_KEY` is set and `BITEME_MENU_READER` = `extract` (default); `ocr` forces the v1 OCR hook.
- Normalisation `app.services.menu.extract.normalize_extract(raw, page_no)` → `MenuItemReview` dicts; accepts three `annotations` shapes (path-keyed dict, mirrored `items[]`, list of `{path|field, confidence, source(s)}`); `low_confidence_fields` = confidence < `BITEME_MENU_LOW_CONF` (0.75) or unparseable price/kcal; printed kcal outside 5–5000 is dropped and flagged.

### 9.2 `menu_review` task (rebuilt)
- `start_menu_review` fixes `input.reader` = `extract` (Document AI **and** an image store configured) | `ocr`; `fast_path` / `classify` set only when those hooks exist.
- `reader='extract'` steps: `prepare_pages` (read photos via `services.image_store`, sha256, optional `services.menu_classifier(bytes) -> {is_menu, label}`, cache lookup, submit all uncached pages in parallel; `external_ref` = JSON `{page_no: {job_id, sha256}}` committed after every submit) → [`fast_read`, optional: `services.menu_fast_reader.read_page(bytes)` → live provisional card, never final] → `extract_page_N` ×pages (optional; `external_ref = job_id` before polling; result `{page_no, items, via: extract|cache|ocr|classify, job_id?}`; failed/rejected job → `services.menu_reader.read_page(path)` fallback, else the page fails alone; still running after `BITEME_DOCAI_PAGE_WAIT_SECONDS` (90) → `RetryableStepError`, re-attaches on retry) → `review` → `match` → `rank`.
- `reader='ocr'` keeps B3 steps `read_page_N`; text menus `read_text`.
- Events: one `card {card: menu_items_review(provisional)}` per finished page (checkpointed), then `waiting_user {reason:'review_menu_items', card}`; a draft save appends another `waiting_user` with `draft_saved: true`.
- `review` seeds `menu_items` (page_no, extract_confidence, source_location, veg_flag, declared `{kcal, currency, low_confidence_fields}`) and returns items with `menu_item_id`; edits are applied by id (changed → `user_edited=true`, new → inserted `user_edited=true`, missing → deleted), order = the user's list.
- `match`: printed kcal → resolver `declared` with source `{source_id, title:'Menu: <restaurant>'|'Printed menu (scan)', attribution}` where `source_id` is a `nutrient_sources` row `kind='menu'` (one per restaurant title + region); writes `menu_items.{food_id, match_score, nutrition, provenance, resolution_id}`.
- `rank`: ranking v3; `reco_items.menu_item_id` and `components[].menu_item_id` link back to the menu row. `menu_scans.status`: `queued → classifying? → extracting | reading → reviewing → matching → ranking → done | partially_done (a page failed) | failed`.
- Result `{scan_id, items, ranked, card, session_id}` (+ `failed_steps` when a page failed → task `partially_succeeded`).

### 9.3 Action change
`verify_menu {scan_id, items, draft?=false}` — `draft:true` saves edits to `menu_items`, appends a `waiting_user` event with the edited card and returns `{task_id, scan_id, status:'waiting_user', draft_saved:true, items, card}`; the task keeps waiting. `draft:false` resumes the task (B3 behaviour).

### 9.4 Storage and cache
- `services.image_store.read(path) -> bytes` (`app/services/menu/store.py`): `BITEME_UPLOAD_DIR` → `LocalImageStore`; `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY` → `SupabaseImageStore` (`GET /storage/v1/object/menu-images/<path>`); 8 MB limit.
- **Migration 010** `menu_extract_cache(image_sha256, schema_version, mode, items, job_id, hits, created_at, expires_at)`, PK (sha, schema_version, mode), service-only (RLS on, no policy), TTL 30 days; expired rows purged by `run_dispatch_cycle` (`stats.purged_extract_cache`).

## 10. Nutrition research agent on Managed Agents [final-B6]

**Principle:** the agent drafts and finds; code verifies, computes and stores. No number the model writes is stored or shown.

### 10.1 Agent spec (`app/agents/nutrition_research.py`)
- `NAME = "biteme-nutrition-research"`, `STAGING_NAME`, `PROMPT_VERSION = "b6.1"`, `MODEL = "sarvam-105b"` (agent model field name unverified until s07).
- `build_spec(allowed_domains, *, name) -> dict` — instructions (v3.1 §11.5), five **function tools** `FUNCTION_NAMES = (lookup_indb, lookup_usda, map_ingredients, compute_nutrition, submit_food_record)`, `builtin_tools(allowed_domains)` = `web_search {allowed_domains}` on; schedules, clarify, sandbox off.
- `active_domains(conn)` = `trusted_domains` rows (sorted, de-duplicated); `kb_documents(rules)` = KB with `nutrition_rules`; `agent_version(spec, kb=None)` = sha256 of canonical spec + KB (name excluded, so staging and production hash equal).
- `job_input(dish, portion, region_key)` — the **only** payload sent to the agent.

### 10.2 Tasks (`app/tasks/resolve_dish.py`)
- `resolve_dish` — system-owned (`user_id NULL`), one live task per `dish_norm` (`upgrade.research_task_for`, idempotency key `research:<dish_norm>:<previous task id|0>`), `max_attempts=4`. Input `{dish, dish_norm, portion, place, region_key}`.
  - `check` — ladder without cache; `{skip, rung}`; skip when the dish now resolves.
  - `research` — session id saved via `set_external_ref` **before** streaming; on retry the stored session is reused (`agent.reattach(sid)` or a new turn with `{…job, "continue": true}`). Output `{outcome: accepted|rejected|no_record|already_resolvable, kind?, food_id?, product_id?, rounds, ended: turn_end|round_limit, submissions[], trace[], session_id}`. Tool writes commit with this checkpoint.
  - `publish` — for every provisional resolution of the dish: re-run the ladder, persist under the same `key_hash` (same `resolution_id`), append `value.upgraded {resolution_id, nutrition}` to the research task **and** every un-notified watcher task; update `menu_items` rows linked by `resolution_id`.
  - Result `{dish, outcome, kind, food_id, product_id, submissions, upgraded[{resolution_id, provenance, dish, portion}]}`.
  - Cool-down: a finished task that did not accept a record blocks a new task for `BITEME_RESEARCH_RETRY_HOURS`.
- `nightly_resolve` — one per UTC day (key `nightly:<YYYY-MM-DD>`) after `BITEME_RESEARCH_NIGHTLY_HOUR`; step `enqueue` starts `resolve_dish` for the top `BITEME_RESEARCH_NIGHTLY_TOP_N` provisional dishes per active region (score = provisional rows + watchers, last 30 days). Result `{started[{dish, region_key, task_id}], skipped_cooldown, date}`.

### 10.3 Upgrade hook (`app/services/research/upgrade.py`)
- `bind_hook(services, conn, *, task_id=None, user_id=None)` → `on_provisional` for the resolver, or `None` when `services["research_agent"]` is unset (then nothing changes vs B5).
- `request_upgrade(conn, res, query, *, services, watcher_task_id, watcher_user_id) -> {task_id, events_url, status:'researching'} | None`.
- Action results that resolve nutrition (`resolve_nutrition`, `explain_dish`, log drafts, menu match) carry `upgrade` next to a provisional `nutrition`; `ActionContext.task_id` (the calling task) becomes the watcher. Clients follow either their own task stream or `events_url`.

### 10.4 Worker-local tools (`app/services/research/tools.py`, `harness.py`, `guard.py`)
- `ResearchTools(conn, job, *, task_id, fetcher, agent_version, dry_run=False, exclude_food_ids=frozenset())`; `.call(name, arguments, call_id) -> {"toolCallId", "output": <json>}` never raises; errors and refusals are returned to the agent as output.
- `run_research(agent, session_id, job, tools, *, max_rounds=12, first=None, resume=False) -> dict` answers **every** call of each `data-function-call-request` with one `submit_tool_results(session_id, request_id, results)`.
- Guard: `identifier_problems(args)` rejects UUIDs, emails, phone-like digit runs, JWT-like tokens and keys such as `user_id`, `email`, `phone`; `assert_job_clean(job)` allows only `dish`, `portion`, `region_key`.
- `submit_food_record {kind: derived|web_published|none_needed, …}` ≤ 3 per task (`MAX_SUBMITS`); returns `{accepted, kind, reasons[], notes[]}` — never numbers.

### 10.5 Verification (`app/services/research/records.py`, rules `data/rules/research_checks_v1.json`)
- **derived:** ≥ `min_drafts` (3) drafts and ≥ 1 trusted cited source; every line's `ingredient_id` must exist (ids come from `map_ingredients`); ingredients in ≥ `ingredient_majority` drafts kept with median grams (a draft listing an ingredient twice is summed); cooked weight = median of drafts whose cooked/raw ratio is within `cooked_to_raw` (else raw weight); coverage ≥ 0.85; draft kcal CV ≤ 0.35; serving and raw-total bounds; kcal density inside the family's `density_bounds` (nutrition_rules); dish-word key ingredients present (`missing_key_ingredient:<word>`); diet derived from ingredient flags (unknown → unset). Persisted as `foods` (`source='derived'`) + active `recipes` row + `recipe_lines`; numbers computed by `compute_lines`.
- **web_published:** URL must be a trusted `brand | chain_menu | public_database` domain; the worker fetches the page itself (`PageFetcher.text(url, allow=)`) and every claimed value must appear **next to its own label** (`values_for(text, key)`: first number ≤ 40 chars after the label, skipping e.g. "saturated fat" for total fat; unit-anchored `95 kcal` / `150 ml`). Persisted as `products` (`per_serving`, `per_100g`) with a `web_page` `nutrient_sources` row.
- Sources from untrusted domains are dropped (`untrusted_source_dropped:<domain>` note). `recipe_publisher` domains are ingredient references only.
- Every submission is logged to `research_submissions` (accepted or rejected, reasons, `agent_version`), never with user data.
- Reason codes (exact): derived — `needs_3_drafts`, `draft<N>:no_lines|too_many_lines|bad_ingredient_id|unknown_ingredient_id:<id>`, `no_trusted_source`, `drafts_disagree`, `no_common_ingredients`, `coverage_below_85pct`, `missing_key_ingredient:<word>`, `raw_weight_out_of_bounds`, `portion_out_of_bounds`, `kcal_density_out_of_bounds`; panel — `panel_source_not_trusted`, `panel_source_must_be_brand_or_chain`, `panel_missing_kcal`, `panel_unverifiable:no_fetcher`, `panel_page_unreadable`, `panel_redirected_off_allowlist`, `panel_value_not_on_page:<key>`, `portion_out_of_bounds`, `kcal_density_out_of_bounds`; tool — `too_many_submissions`, `unknown_kind:<kind>`, `no_confident_match_in_indb_or_usda` (`none_needed`). Notes (not reasons): `untrusted_source_dropped:<domain>`, `fetch_error:<Exception>`.

### 10.6 Providers
- `ResearchAgent` protocol (`app/providers/sarvam_managed_agents.py`): `start_session() -> str`, `stream_turn(sid, text) -> Iterator[event]`, `submit_tool_results(sid, request_id, results) -> Iterator[event]`, `reattach(sid) -> Iterator | None`, `agent_version`. `ManagedAgentsClient(agent_id, agent_version=None, sdk=None)`; `default_research_agent()` → `None` without `BITEME_RESEARCH_AGENT_ID` / `SARVAM_API_KEY`. Policy `sarvam_managed_agent`.
- `PageFetcher(timeout=8, max_bytes=2_000_000, client=None, host_ok=_public_only).text(url, allow=None) -> (final_domain | None, text)`. No automatic redirects; every hop (max 3) must be https on port 443, pass `allow(domain)` and resolve only to global IPs **before** it is requested. Policy `web_fetch`.
- Services: `research_agent`, `page_fetcher` (built in `app/api/v3/runtime.py`).

### 10.7 Migration 011 (`011_research_agent.sql`)
- `resolution_watchers(resolution_id, task_id, user_id, created_at, notified_at)` PK (resolution_id, task_id); RLS: owner read.
- `research_submissions(id, task_id, dish, dish_norm, region_key, kind derived|web_published, outcome accepted|rejected, reasons, record, food_id, product_id, agent_version, created_at)`; RLS on, service-only. Enums `vocab.ResearchKind`, `vocab.ResearchOutcome` (drift test covers both).
- Index `nutrition_resolutions_upgrade_task`.

### 10.8 Trusted domains, eval and deploy
- `scripts/seed_trusted_domains.py` seeds `data/trusted_domains_v1.json` (idempotent): global + India + Bengaluru + US / US-CA rows; **every row's licence/ToS unverified** (notes per row).
- `evals/nutrition_accuracy.evaluate_agent(conn, agent, *, n=30, agent_version, record=True)` — hold-out INDB dishes hidden from the agent (`exclude_food_ids`), dry-run tools (nothing persisted), suite `nutrition_accuracy_agent` in `eval_runs`.
- `scripts/deploy_research_agent.py`: `deploy(conn, client, *, promote, agent_id=None)` — staging agent first; promotion raises `GateClosed` unless a passing `nutrition_accuracy_agent` run exists **for the exact `agent_version`**.

## 11. Voice gateway [final-B7]
Code: `app/api/v3/voice.py` (routes), `app/voice/` (`session.py` connection, `turns.py` planning/confidence, `referents.py`, `lang.py`, `speech.py` sentence chunker, `voices.py`, `acks.py`), providers `sarvam_stt.py`, `sarvam_tts.py`, `sarvam_text.py`.

### 11.1 `WS /api/voice/stream?access_token=<jwt>`
- Auth: browsers cannot set WS headers → token in the query, verified by `services["ws_auth"](token) -> UUID | None`. **MERGE (required):** wire v1's Supabase JWT verifier. `BITEME_ENV=test` also accepts `?debug_user_id=`. Close codes: `4401` unauthenticated · `4503` runtime not ready.
- Client → server text frames: `{"type":"start","language"?:"auto"|"hi-IN"…,"voice_id"?,"conversation_id"?,"sample_rate"?:16000}` · `{"type":"end_of_speech"}` (client VAD; optional) · `{"type":"barge_in"}` · `{"type":"text","text","language"?}` (typed utterance, same path as speech) · `{"type":"confirm","confirmed":bool}` · `{"type":"ping"}` → `{"type":"pong"}` · `{"type":"stop"}`.
- Client → server binary frames: **PCM s16le mono at `sample_rate` (8000 or 16000) only.** Opus is not accepted (no decoder in the stack) — the client must send PCM (AudioWorklet).
- Server → client text frames: §4.1 envelopes. Stored task events of the turn's task keep their `seq`; voice-only events (`voice.*`, `caption.*`, `tts.*`, `ui.highlight`) carry `seq: null` and are never stored.
- Server → client binary frames: audio of the utterance announced by the preceding `tts.start` (`audio_format` from `voice.ready`, `BITEME_TTS_CODEC`, default `wav`). One `tts.start` → n binary frames → `tts.end{interrupted}`.

### 11.2 Turn
STT final (or `text`) → language detect (STT code → script → `/text-lid`) → non-English text translated to English for routing → plan: referent (§11.3) · yes/no for a pending confirm · B4 router → `voice_turn` task row + `ack` event committed → turn runs inline → events forwarded, `text.delta` cut into sentences and spoken in order; non-English replies and card text (`reasons`, `headline`, `tweaks`; dish names untouched, `original_text` kept) go through Translate. If nothing is speaking after `BITEME_VOICE_ACK_AFTER_MS` the pre-rendered ack clip plays. A new final transcript supersedes the running turn.
- **Confidence:** STT confidence < `BITEME_VOICE_MIN_STT_CONF` → read back + one question, nothing runs; a write with STT confidence < `BITEME_VOICE_WRITE_STT_CONF` → read back, runs only after "yes"; Decisions-API route confidence < `BITEME_VOICE_MIN_ROUTE_CONF` → read back.
- **Writes** go through the Action Registry with `channel='voice'` (meal logs `source='voice'`): spoken confirmation + `undo` card. `confirm_write` parks on a `confirm` card and runs once after "yes" / `confirm{confirmed:true}`.
- **Barge-in** (explicit, or a partial transcript while audio plays when `BITEME_VOICE_AUTO_BARGE_IN=1`): cancels playback + queued speech (`tts.end{interrupted:true}`) and interrupts the model stream; checkpointed task state is kept; logged as `interaction_log` kind `barge_in`.

### 11.3 Referents (`app/voice/referents.py`, from `conversation_state.working`)
"I'll have the second one" / "number two" → `choose_dish` (item #2 of `last_reco`, + `ui.highlight`); "log it" / "I had that" / "log the second one" → `draft_log` of the chosen/named item; "make it half" / "double it" → `draft_log` of the open draft with every portion × factor (numbers recomputed by code); "undo that" → router fast path `undo {}`. Works on the English gloss of non-English utterances. No referent target → falls through to the router.

### 11.4 `voice.trace` fields
`turn, task_id, language, intent, route_source, fast, tool, speech_end_to_final_ms, final_to_planned_ms, final_to_first_text_ms, final_to_first_audio_ms, speech_end_to_first_audio_ms, speech_end_to_first_reply_audio_ms, tts_first_chunk_ms, ack_played, utterances, interrupted, notes[]` (`notes` e.g. `barge_in:auto`, `confirmed`, `confirm_cancelled`, `ack_clip_missing`, `tts_error:<Exc>`, `not_spoken:no_tts`). `speech_end_*` is measured from the client's `end_of_speech` or the server VAD silence.

### 11.5 Voices (`app/voice/voices.py`)
`speaker_for(language, voice_id) -> (model, speaker)` — never empty: profile voice if its tag matches the language → configured native persona (`BUILTIN` + `BITEME_TTS_SPEAKERS` JSON) → profile voice → `simran_en_customer`. Built-in: en `simran_en_customer`, hi `aparna_hi_customer` (live in B0); ml `sreejith_ml_customer`, od `ipsita_or_customer` (docs only). Tamil/Kannada/Telugu native personas must be configured.

### 11.6 Acknowledgement clips (`app/voice/acks.py`)
`AckStore.warm(language, model, speaker)` renders the short ack phrases once (Bulbul; non-English text via Translate) at session start; `clip_id = sha1(model|speaker|language|text)[:16]`, cached in memory + `BITEME_VOICE_ACK_DIR`. `GET /api/voice/acks/{clip_id}` returns the clip (auth required; 404 if not rendered). The `ack` event's `audio_clip_id` names it.

### 11.7 Providers
- STT `SarvamRealtimeSTT.open(language, sample_rate)` → `wss {SARVAM_WS_BASE}/speech-to-text-realtime/ws` (header `api-subscription-key`); audio `{"event":"audio_input","audio":b64}`, end `{"event":"flush"}`; events normalised to `STTEvent(kind partial|final|speech_start|speech_end|error, text, language, confidence)`. Endpointing `BITEME_STT_ENDPOINTING` (`vad`) / `BITEME_STT_SILENCE_MS`.
- TTS `SarvamStreamingTTS.stream(text, language, speaker, model)` → `wss …/text-to-speech/ws?model=…&send_completion_event=true`; `config{language_code,speaker,output_audio_codec}` → `text` → `flush`; yields audio chunks until the completion event.
- Text `SarvamText.translate(text, source, target)` (`POST /translate`), `identify(text)` (`POST /text-lid`); both behind `resilience.guarded`.
- **None of the three was called live in B7**; shapes come from the docs and B0, and are tested against local fakes.

### 11.8 Change to `log_draft` parsing [B7]
`parse_parts` strips a spoken lead-in ("I had / I ate / log / add …") and a trailing time phrase ("for dinner", "today") before splitting. Needed because the B4 router passes whole "I had …" sentences; without it items were named "I had 2 chapati" and "make it half" scaled the wrong thing.

## 12. Personal & place-aware intelligence [final-B8]
Code: `app/services/personal/` (`places.py`, `location.py`, `region.py`, `memory.py`, `meal_context.py`, `context_prefs.py`, `home_picks.py`), `app/actions/handlers/personal.py`, `app/api/v3/personal.py`, `app/tasks/precompute_picks.py`. Data: `data/places_v1.json`, `data/season_map_v1.json`, `data/festivals_v1.json` (empty). No migration (008 already had every table/column).

### 12.1 Location (`location.refresh(conn, user_id, *, gps=None, ip=None, ip_geo=None)`, `location.current(...)`)
- Precedence: **GPS** (only with `location_consent='gps'`; used only if within `BITEME_GPS_MATCH_KM` (50) of a gazetteer city — no guessing; a GPS row younger than `BITEME_GPS_FRESH_HOURS` (12) beats IP) → **IP** (consent `gps`|`ip_only`; public IPs only; provider `BITEME_IPGEO_PROVIDER=none|ipinfo` + `BITEME_IPGEO_TOKEN`; client IP from the socket, or `X-Forwarded-For` only when `BITEME_TRUST_PROXY=1`) → **profile** (`home_city` via gazetteer, else `region_state`, else `home_country` → e.g. `IN`). Consent NULL (never asked) = profile only. Winner stored in `user_locations` (coords rounded to 2 dp).
- `current()` never calls a provider (hot path): stored row, else the profile region. Used by recommendations, resolver calls, meal context and the orchestrator's `today.place`.
- `PUT /api/me/location` body `{consent?, city?, lat?, lon?}` (extra keys → 422). Consent/city change runs action `set_location` first (`Idempotency-Key` optional, generated if absent) → response `{location: {region_key, label, source, city, state, country, consent, notes[]}, action: <action response with undo> | null}`. Notes: `gps_ignored_no_consent`, `gps_unmatched`, `ip_provider_not_configured`, `ip_lookup_failed`. A changed location expires cached picks.
- `set_location {consent, city?}` (reversible): sets consent; a known city sets `profiles.home_city/home_country/region_state`, an unknown one only `home_city`; then refresh. Undo restores the profile fields, consent and the previous `user_locations` row.

### 12.2 Region priors and source chips (`personal/region.py`)
- `dish_fit(region, region_states, source, family)`: 1.0 if tagged with the user's state; 0.5 if same country by dataset (indb→IN, usda→US) or family cuisine (indian→IN, global→US); else 0. `template_fit(region, tpl)` same on `meal_templates`. Combo `region_fit = max(template_fit, dish_fit(main))`; candidates within a family sort by `-dish_fit`. Scorer weight `W_REGION` 0.10 (feature, never a filter).
- Resolver dish rung: equal match scores → `preferred_datasets(region_key)` (US: usda > indb; else indb > usda).
- `source_chip(conn, nutrition, region_key)` → `{card:'source_chip', provenance, label, place, sources}`; label `"<short sources> · Based on <place> sources"`, `place` = most specific level shared by the source region (dataset country / `nutrient_sources.region_key`) and the user region; no shared level → no phrase. Used by `resolve_nutrition`, `compare`, `explain_dish`, every `reco_item`.

### 12.3 Memory
- `parse_fact(text) -> [ParsedFact(fact_key, text, value)]` (deterministic): `allergy:<item>`, `dislike:<item>` (value.words = singular+plural), `like:<item>`, `diet:pref` {diet}, `routine:<slot>` {slot, when}, else `note:<sha1[:10]>`. Lists split ("peanuts and cashews" → two facts).
- Effects (`memory.effects`): stated allergies → allergens, dislikes → avoided (hard filters, exclusion reason "you avoid <x>"), `diet:pref` overrides the profile diet, likes → `context_fit` evidence. Routines/notes reach the orchestrator only.
- Read views (v3.1 §2.5): `orchestrator_view` = active stated facts, then active inferred patterns with confidence ≥ 0.6 prefixed "(pattern)", max 20 (rejected/deleted never); `verifier_view` = merged hard constraints; `nutrition_agent_view` = `{}`.
- Actions: `remember_preference {fact}` → `{facts:[fact]}`, undo deletes the new facts and re-activates the previous fact of the same key; `forget_preference {memory_id}` → status deleted, undo re-activates.
- Routes: `GET /api/memory?include=active|all` → `{facts:[{id, kind, fact_key, text, value, confidence, source, status, evidence_count, updated_at}]}` (`all` adds rejected inferences). `PUT /api/memory/{id}` `{text?}` (stated only; one fact per edit; same key → updated in place, new key → old deleted + new fact) `| {status:'rejected'|'active'}` (inferred only) → `{fact}`; 404 unknown/deleted, 409 key conflict on re-activate, 422 wrong kind. `DELETE /api/memory/{id}` = `forget_preference` (action response with undo). Every memory change expires cached picks.

### 12.4 Meal context and context preferences
- `create_meal(..., context=None)` always writes `daypart` (local hour: early_morning 04–07, morning 07–11, midday 11–15, afternoon 15–18, evening 18–22, late_night), `day_type` (festival only from `festivals_v1.json`, else weekend/weekday), `season` (`season_map_v1.json`, most specific region prefix; unmapped month → NULL), `place_region_key` (current location), `is_travel` (state or country ≠ home; unknown home state → country only), `channel` (given → restaurant log or restaurant reco session → `eat_out` → home → `cooked`), `company`/`occasion` only when given.
- `context_prefs.rebuild(conn, user_id)` (runs in the analytics/habits_rebuild sender after v1's builder, then refreshes picks): `preference_stats` rows `context_key='all'` (global share) and per context key, `smoothed = (n_cs + K·p_s)/(n_c + K)`, K=`BITEME_PREF_SHRINK_K` 5, min support `BITEME_PREF_MIN_COUNT` 3 across ≥ 2 ISO weeks, season keys only with > 1 season, window `BITEME_PREF_WINDOW_DAYS` 180. Lift ≥ `BITEME_PREF_MIN_LIFT` 1.3 → inferred fact `pattern:<context_key>:family:<family>` ("You often have dal in the evening (8 meals)", evidence = meal ids), updated in place; unsupported patterns deleted; **rejected patterns are never re-asserted**.
- `ContextFit(conn, user_id, context_keys, likes)(combo) -> (fit 0..1, evidence)`: best `(lift-1)/1.5` over component families/foods for the current keys (daypart, day_type, season, channel cooked|eat_out, is_travel), **skipping rejected patterns**; a stated like gives 0.6. Scorer weight `W_CONTEXT` 0.08; the evidence line is kept in the item's top-3 reasons.

### 12.5 Home picks (`personal/home_picks.py`, task `precompute_picks`)
- `GET /api/home-picks?slot=` (default = current slot): fresh row → `{status:'fresh', slot, local_date, picks:{card: reco_list, context}, computed_at, context_hash, served_ms}` (one PK read, no ranking) and the next slot is scheduled if missing; else `{status:'stale'|'missing', picks: last|null, task_id, events_url, context_hash, served_ms}` and a `precompute_picks` task is scheduled.
- Task `precompute_picks` input `{slot, local_date, reason: app_open|stale|next_slot|log|habits_rebuild}`, idempotency key `picks:<date>:<slot>:<context_hash>:<30-min bucket>`; step `compute` (skips if a fresh row with the same hash exists; else `recommend` home with persist) → `card` event; result `{slot, local_date, skipped, context_hash, items}`. Never listed in `GET /api/tasks/active`.
- `context_hash` = sha256(slot, date, goal, targets, eaten kcal (10-kcal buckets), region, diet, allergies, avoided, memory version, preference-stats version, rules version)[:24]. Freshness is kept by expiry/invalidation: logs (+ immediate precompute), undo/delete, goal, memory, location, habit rebuild (+ precompute). TTL `BITEME_PICKS_TTL_MINUTES` 180.

### 12.6 recall / my_patterns (read)
- `recall {query}` deterministic: place ("in Goa" → state; "in Bengaluru" → city; via `meal_logs.place_region_key`), time (today, yesterday, last week, last month; default 365 days), slot word, remaining dish words (regex over item names) → `{query, filters, meals:[{meal_id, local_date, slot, items, place, travel}], count}` (max 20).
- `my_patterns {context?}` → active inferred patterns, highest confidence first, optionally filtered by a context word.

## 13. Hardening, observability, eval gate [final-B9]
Code: `app/core/obs.py`, `app/core/ratelimit.py`, `app/core/usage.py`, `app/services/retention.py`, `evals/nightly.py`, `scripts/smoke_e2e.py`, `scripts/usage_report.py`; data `data/pricing_v1.json`; migration **`012_ops_hardening.sql`** (`rate_limit_counters`, `ai_usage`, indexes `ai_task_events_created`, `conversation_state_expires`, `ai_usage_created`, `ai_usage_task`; both tables service-only, RLS on, no policy).

### 13.1 Rate limits (`ratelimit.RateLimiter(factory).check(user_id, bucket) -> Decision`)
- Per user, fixed windows counted in Postgres (one upsert per request). Buckets/defaults: `assistant` 20/60 s + 400/day (POST `/api/assistant/turn`) · `ai_action` 30/60 s + 600/day (actions in `ratelimit.AI_ACTIONS`: recommend_meals, make_it_fit, compare, what_if, resolve_nutrition, explain_dish, draft_log, verify_menu) · `menu_scan` 6/60 s + 60/day (start_menu_review) · `voice_session` 10/60 s + 100/day (WS connect → close 4429) · `voice_turn` 30/60 s + 1000/day (utterance → `voice.error rate_limited`). Writes/undo/profile/memory/navigation are not limited.
- Env: `BITEME_RL_<BUCKET>="n/secs[,n/secs]"`, `BITEME_RATE_LIMIT_ENABLED`. Denied attempts count. DB error → **fail open** (logged). `services["rate_limiter"]=None` disables (evals).

### 13.2 Structured logs (`obs.scope(**ids)`, `obs.event(logger, msg, **data)`, `obs.configure_logging()`)
- JSON line: `ts, level, logger, msg` + context `request_id, task_id, task_kind, step_no, step, step_id ("<task_id>/<step_no>"), tool, provider, voice_session` + `data{}` + `exc`. No user ids/e-mails in log context (task_id is the join key).
- Emitted by the runner: `task.run {attempt, worker}`, `step.finished {name, ms}`, `step.failed {name, error, ms}`, `task.ended {outcome, ms}`; resilience: `breaker.open|breaker.closed {provider, failures, reset_after_s}`; ratelimit `rate_limited`; retention `retention.run`. Context follows into the provider pool, the assistant tool pool (`tool=<action>`), voice TTS/translate (`tool=voice.tts|voice.translate`).
- `RequestContextMiddleware` (pure ASGI, SSE/WS safe) is installed by `install_v3`. Standalone/worker: `BITEME_LOG_FORMAT=json|text`, `BITEME_LOG_LEVEL`.

### 13.3 Usage and cost (`usage.record(provider, operation, **fields)`, table `ai_usage`)
- Metering proxies installed by `build_runtime` around `chat`, `translator` (+ language id), `tts`, `stt`, `docai`, `research_agent`, `page_fetcher`, the Decisions client; embeddings meter inside the provider. Units: chat → `input_tokens/output_tokens` (from the response `usage`), `units=1 calls`; translate/LID/TTS → `chars`; STT → `audio_seconds` (PCM bytes / 2 / rate); Doc AI → `pages`; embeddings → `texts`; agent/fetch/router → `calls`. Every row: `task_id, task_kind, step_no, step_name, tool, user_id, latency_ms, ok`.
- `tool` = assistant tool/action being executed, else the step name, else the voice stage. `user_id` comes from `usage.as_user` (runner, action route, voice session) — never logged.
- Cost = `pricing_v1.json` (`<provider>:<model>` or `<provider>:*`; per-1k-token or per-unit prices; `BITEME_PRICING_FILE` override). **Prices ship NULL (unverified) → `cost` NULL** until filled. Async writer (`UsageSink`, batch insert, drained on shutdown; failures drop telemetry rows, never the request). Report: `usage.summary(conn, since_hours, group)` / `python -m scripts.usage_report`.

### 13.4 Breakers (all providers)
`guarded` (sync calls), **`guarded_iter`** (Managed Agents event streams + session create via `breaker().call`), **`async_guard`** (Saaras STT connect, Bulbul TTS connect+stream), embeddings now `guarded("sarvam_embeddings")`. Failures counted: timeouts, connection errors, HTTP 429/5xx, and the same inside a wrapped exception's `__cause__` chain; our 4xx never trips. Open → `CircuitOpen` (retryable; runner backs off). `GET /health` (standalone) → `{ok, providers:{name:{state, failures}}, usage_sink:{written, dropped}}`.

### 13.5 Retention (`retention.run(conn) -> counts`; `maybe_run(factory)` in every dispatch cycle, at most once per `BITEME_RETENTION_INTERVAL_MINUTES`)
`conversation_state` expired > grace (1 h) · `ai_task_events` > 7 d of finished/expired tasks · expired `waiting_user` tasks > 7 d → `cancelled` · Home-picks precompute `reco_sessions` (`input.origin='home_picks'`, set by `home_picks.compute` since B9) > 14 d with no meal log / reminder / scan / logged item / current cache row · `rate_limit_counters` windows ended > 1 d · `ai_usage` > 90 d. Batched deletes; env in `.env.example`. Dispatch stats gain `retention`.

### 13.6 Privacy at the agent boundary (`research.guard.PrivacyGuardedAgent`, installed by `build_runtime`)
Outbound `stream_turn` text must be a clean job (`dish, portion, region_key[, continue]`; `assert_job_clean`); outbound tool results must contain no UUID/e-mail/token. Violation → `PrivacyViolation` (code `privacy_violation`, not retried) before anything is sent. Wrapping order: meter → privacy guard → provider.

### 13.7 Evals and the gate (`python -m evals.nightly`)
Suites `reco_rules`, `voice`, `nutrition_accuracy`, `resolve_coverage`, `nutrition_accuracy_agent`; **every suite gets an `eval_runs` row** (ran → its own row; skipped/error → `passed=false`, `metrics.status`, reason in `notes`) + a `nightly` summary row (`metrics.suites`, `gate`, `gate_passed`). Exit 0 iff all gate suites (`BITEME_EVAL_GATE`, default `reco_rules,voice`) ran and passed. Staging DB only (`BITEME_EVAL_DSN`). Fixed in B9: `evals.reco_rules.run` / `evals.voice.run` return `passed` as a boolean (the case count moved to `passed_cases`).

### 13.8 Smoke (`python -m scripts.smoke_e2e`)
Fresh DB → migrations 001–012 → seeds → app on a real socket (uvicorn) → 19 steps over HTTP/SSE/WS (see the script header). Offline fakes without a Sarvam key; `--live` uses real providers. Exit 0 only when every step passes.

## 14. F1 frontend runtime
Client: `frontend/src/lib/runtime/`. No new server routes; uses §4 contracts and the B3/B9 task and action routes.
- **Types** — `contracts.ts` mirrors `app/domain/vocab.py` + `app/domain/contracts.py` (enums, `EventEnvelope`, `Nutrition`, all cards, `TaskSummary`, `ActionResponse`). Hand-maintained; update with the Python contracts. Legacy UI types stay in `lib/types.ts`.
- **Transport** — `request/requestJson(path, init, owner?)` → `${VITE_API_BASE}/api${path}` with the Supabase bearer token. `owner` (Supabase user id) refuses the call if the signed-in account changed. Errors: `RuntimeError {status, code, message, retryAfterSeconds, details}` from `{error:{code,message,details}}` or FastAPI `{detail}`; status 0 = network.
- **`useTaskStream(taskId)`** → `{events, summary, error, state, reconnect}`. `GET /api/tasks/{id}`, then `GET …/events` via fetch with `Last-Event-ID: <last cached seq>`. Events cached per account in IndexedDB (`<uid>:events:<task>`, last 300). Stops when the task is terminal or `waiting_user` and nothing is unseen; reconnects with exponential backoff (1 s → 15 s); 401/403/404 stop. `reconnect()` re-observes; it never re-runs a task.
- **`useAction(name, {optimistic?, invalidate?})`** → TanStack mutation over `POST /api/actions/{name}`; input `{args, key?, confirmed?}`. Always sends `Idempotency-Key` (caller key, else a fresh one) and `X-Action-Channel: ui`; `confirmed` adds `X-Confirm: true`. `needsConfirmation(e)` detects 409 `needs_confirmation`. Optional optimistic cache update rolls back on error. A returned `undo` card is shown for `min(10 s, expires_at − now)`; Undo = `POST /api/actions/{action_id}/undo` with key `undo:<id>`.
- **Offline writes** — `queueConfirmedLog(draftId)` stores `{draftId, key: "confirm:<draftId>"}` under `<uid>:queue:confirm_log:<draftId>` and registers Background Sync tag `biteme-f1-writes`. `drainQueuedLogs()` sends in order on app start, `online`, queue change and the worker's `biteme:sync` message; `draft_already_logged` counts as done; non-retryable 4xx are removed and reported; network/429/5xx keep the rest. Only reviewed v3 drafts are queued — legacy `POST /api/meals` is never retried (not idempotent). Tokens are never stored on the device by this code.
- **UI** — `RuntimeFoundation` (resume banner from `GET /api/tasks/active`, progress, Retry = `POST …/resume {input:{}}` for failed tasks, Cancel = `POST …/cancel`, queue status, undo toast) and `RuntimeLog` (resumable meal log). Rendered only when `VITE_RUNTIME_V3=true` and not demo mode.

## 15. F2 nutrition presentation
Client: `lib/runtime/nutritionView.ts`, `components/NutritionProvenance.tsx`, `MealComboCard.tsx`, `ResearchNutrition.tsx`. No wire changes.
- **`NutritionPanel({nutrition, events?, chip?, refining?})`** — eight nutrients from the §4.3 `Nutrition`. Provisional: server `range` when present, else `≈ value`; `null` shows "Not available" (never 0). Refining shimmer only when the caller says a research task is active.
- **`SourceChip({nutrition, chip?})`** — label = backend `SourceChipCard.label` (place-aware, B8) only while its provenance and sources equal the shown value; otherwise the provenance label. Opens a native `<dialog>` with titles, safe http(s) links, publisher, attribution, portion, status, confidence.
- **`applyUpgrades(initial, events)`** — for a provisional value with `resolution_id`, applies `value.upgraded {resolution_id, nutrition}` only when ids match and the payload is a valid final `Nutrition` (sources required except user/demo/estimate; non-negative finite numbers). Replaces the whole object; never downgrades a final value; never mutates logs.
- **`ResearchNutrition({nutrition, chip?, upgrade?})`** — observes B6 `upgrade.task_id` (shared `resolve_dish` task) with `useTaskStream`.
- **`MealComboCard({item, events?, references?, refining?, onChoose?, choosing?})`** — renders a server `RecoItemCard` as-is (tier, rank order, anchor badge, combo nutrition + `source_chip`, components, reasons, tweaks) and caller-supplied reference ingredients. No client re-ranking or total recomputation. `onChoose` is intent only.

## 16. F3 progressive screens
Client: `lib/runtime/recoView.ts`, `components/reco/*`, `features/v3/*`. No wire changes; uses existing routes/actions.
- **Routing** — `V3Route({screen: "home"|"cook"|"today", legacy})` wraps the `/`, `/cook`, `/today` route elements. Flag off (`VITE_RUNTIME_V3` ≠ true): legacy screen only. Flag on: v3 surface first; Home/Cook keep the classic screen collapsed, Today keeps it below.
- **Home** — `GET /api/home-picks[?slot=]` → `{status: fresh|stale|missing, slot, local_date, picks, computed_at?, task_id?}`. Cached picks render immediately (stale shown with a note). When not fresh and `task_id` is present, `useTaskStream(task_id)` follows the precompute task; skeleton copy comes only from real `step.started` events; on settle the picks query is refetched.
- **Cook** — action `recommend_meals {context: "home", slot, anchor?}` → `result {card: RecoListCard, context, anchor_status}`. Skeleton while the request is in flight (static label, no percentage). `anchor_status: "excluded"` shows a diet/allergy note.
- **Results** — `RecoResults({list, context?, events?, stale?})`: context chip first (slot, place/region, kcal left, diet — only fields present), headline, then `MealComboCard`s in server order (anchor or Best #1 first), revealed with a 90 ms stagger (off under reduced motion), disclaimers and excluded items. Reference ingredients: `GET /api/foods/{food_id}/reference` per distinct component food id (failures ignored).
- **`normalizeRecoList(x, kind)`** accepts RecoListCard, `{card}`, `{items}` or `RecoItemCard[]`; drops malformed items; never reorders.
- **`stepCopy(name)` / `currentStep(events)`** map real step names to copy; unknown steps show their own name.
- **Today** — `get_day` (read) → DaySummaryCard; `delete_meal {meal_id}` (reversible; undo toast from F1). Query `["v3","day"]` refreshes on F1 invalidations (undo, queue drain), focus and every 60 s.

## 17. F4 menu scan review
Client: `lib/runtime/menuView.ts` (pure), `menuUpload.ts`, `menuSession.ts`, `components/menu/*`, `features/v3/MenuScanV3.tsx`. No backend or wire changes.
- **Routing** — `V3Route` gains `screen: "scan"` (wraps `/scan`). Flag off: classic ScanPage only. Flag on: v3 scan first, classic collapsed.
- **Upload** — client uploads each page to private bucket `menu-images` (override `VITE_MENU_BUCKET`) at `<user_id>/scans/<scanKey>/p<n>.<jpg|png|webp>`, upsert; JPEG/PNG/WebP ≤ 8 MB; ≤ 6 pages. Storage paths (not bytes) go to `start_menu_review {images, slot, restaurant_name?}` with Idempotency-Key = scanKey → `{task_id, scan_id, status, events_url}`.
- **Progress** — `useTaskStream(task_id)`. Page tiles: `step.*` events named `…_page_<n>` → reading/done/failed (error.message); the latest `menu_items_review` card's `pages[].status` (done · failed · pending · not_menu) overrides; local state (uploading, retry) overrides last. No event → "Queued". Step copy only from real step names.
- **Items** — latest `menu_items_review` from `card` or `waiting_user` events; read-only while reading, editable when the last lifecycle event is `waiting_user`. Low-confidence fields (`low_confidence_fields[]`) are highlighted; one tap opens an editor; an edited field is un-flagged. Only keys present on the item (plus flagged ones) are editable; all other keys round-trip unchanged.
- **Reload-safe edits** — every edit is written to IndexedDB (`biteme-f4` / `kv` / `menu:current`, owner-checked) and, 1.5 s after the last edit while waiting, sent as `verify_menu {scan_id, items, draft: true}` (server appends a waiting_user card). On reload the task stream replays; local edits win over the server card.
- **Per-page retry** — there is no per-page retry action. A retry uploads the photo again (`p<n>-retry-<ts>`) and starts a one-page `start_menu_review`; when that task parks on `waiting_user` with page status done, its items replace page n's items (renumbered, `menu_item_id: null` → inserted by verify_menu), then the helper task is cancelled (`POST /api/tasks/{id}/cancel`). Other pages are untouched and the main task keeps going. Each retry creates its own `menu_scans` row.
- **Finish** — `verify_menu {scan_id, items (named, ≤150), draft: false}` → stream reconnect → match/rank steps → `task.finished`. Ranked combos: a `reco_list` card event if present, else `recommend_meals {context: "restaurant", slot, constraints: {scan_id}}`; re-rank with `anchor` (named dish first; `anchor_status` not_on_menu / excluded shown as a note). Results use F3 `RecoResults`.
- **New scan** — cancels a waiting/reading task (best effort) and clears the IndexedDB session.

## 18. F5 Voice Lounge (client)
Client: `lib/voice/{protocol,audio,player,mic,useVoiceSession}.ts`, `components/voice/*`, `features/v3/VoiceLounge.tsx`. No backend or wire changes; implements the client side of WS /api/voice/stream (backend `app/voice/session.py`, B7).
- **Mount** — `<VoiceLounge />` after `<RuntimeFoundation />` in App.tsx; renders nothing unless `VITE_RUNTIME_V3=true`. Floating launcher → full-screen lounge → "minimise" bar (the app stays usable underneath).
- **Connect** — `ws(s)://…/api/voice/stream?access_token=<supabase access token>`; URL = `VITE_VOICE_WS_URL`, else `VITE_API_BASE_URL`/`VITE_API_URL`, else page origin. On open: `{"type":"start","language":"auto"|code,"sample_rate":16000,"conversation_id"?}`. Ping every 25 s. Close 4401/4429/4503 → message + text fallback; other closes → up to 3 reconnects (0.5/1/2 s… backoff) re-using conversation_id, then text fallback.
- **Mic** — getUserMedia (echoCancellation, noiseSuppression, autoGainControl) → AudioWorklet (ScriptProcessor fallback) → 16 kHz mono PCM s16le binary frames (~43 ms). Client VAD (int16 RMS ≥ 500; ≥ 1400 and 4 frames while TTS plays) sends `end_of_speech` after 700 ms quiet.
- **Barge-in** — VAD speech while audio plays, a tap on the mascot/Stop, Esc, or a typed message: audio stops locally first (gain 0 + all sources stopped, late frames dropped, racing `tts.start` ignored until `tts.end{interrupted}`/next `caption.final`/1.5 s), then `{"type":"barge_in"}`. Server-side auto barge-in (new partial) also arrives as `tts.end{interrupted:true}`.
- **Playback** — binary frames belong to the last `tts.start`. RIFF/WAV frames (default `BITEME_TTS_CODEC=wav`) are parsed and scheduled gaplessly; headerless frames continue the last WAV format; `linear16` without header uses `tts.start.sample_rate` or 22050 Hz (assumption); other codecs via decodeAudioData (per frame, else at `tts.end`).
- **Rendering** — `caption.partial` (live line), `caption.final` (new turn, language tag), `ack`, `text.delta` (per step_no; a re-started step replaces its text), `card` (reco_list/reco_item/log_draft/day_summary/source_chip/followup; checkpointed replaces provisional of the same type; kcal always with provenance + sources), `undo` card → chip (min(expires_at, 10 s); tap = `POST /api/actions/{id}/undo`, key `undo:<id>`; or say "undo"), `waiting_user{needs_confirmation}` → confirm card (`{"type":"confirm","confirmed":bool}`), `ui.navigate` → route change (home `/`, scan/camera/eat_out `/scan`, cook, today[?log], me; unknown ignored) + lounge minimises, `ui.highlight{target_id}` → `[data-voice-target]` or `[data-voice-rank]` glow, `voice.error` (stt_unavailable → text mode).
- **Mascot** — idle / listening (mic level ring + lean-in) / thinking (only after a real `step.started`/`tool.started` in the current turn) / speaking (analyser RMS of the TTS output).
- **Language** — indicator + selector (Auto + 11 languages) → re-sends `start` with the code; caption language tags.
- **Text fallback** — typed input always present; over WS it is `{"type":"text"}`; when WS is unavailable, `POST /api/assistant/turn {text, stream:false}` + task SSE (F1 `useTaskStream`) through the same reducer.

## 19. F6 personal surfaces + text assistant (client)
Client: `lib/personal/{memoryView,locationView,voicePrefs,api}.ts`, `lib/assistant/{chat,useAssistant}.ts`, `components/personal/*`, `features/v3/{AssistantPanel,PersonalV3}.tsx`. **No backend or wire changes**: only routes and actions from B4/B7/B8 (§4, §8.3, §12) are used. Behind `VITE_RUNTIME_V3`.
- **Mount** — `<AssistantPanel />` after `<VoiceLounge />` (text launcher "Ask" + `LocationBoot`); route `/you` → `PersonalV3` (memory, Garden patterns, location, voice). `GardenPatterns` is self-contained and can also be embedded in the v1 Garden page.
- **Text assistant** — `POST /api/assistant/turn {text ≤1000, stream:false, language, conversation_id?}` + `Idempotency-Key` → `{task_id, conversation_id}`; events through F1 `useTaskStream(task_id)`, deduped by (task_id, seq), folded by F5 `reduceLounge` (ack, step-scoped `text.delta`, provisional→final `card`, `undo` card → chip ≤10 s → `POST /api/actions/{id}/undo` key `undo:<id>`, `waiting_user{needs_confirmation}` → Yes `POST /api/tasks/{id}/resume {input:{confirmed:true}}` / No `POST /api/tasks/{id}/cancel`, then the stream reconnects). `ui.navigate` → F5 `pathForScreen` (unknown screens ignored). One turn at a time. conversation_id + reply language kept in sessionStorage; "New chat" drops them. After `task.finished|failed`, written tools (`tool.finished.name`) refresh the matching query keys (memory, home-picks, day, me).
- **Memory** — `GET /api/memory?include=all` → `{facts:[{id, kind, fact_key, text, value, confidence, source, status, evidence_count, updated_at}]}`. Stated facts: add = action `remember_preference {fact}` (undo chip); edit = `PUT /api/memory/{id} {text}` (one fact per edit; a different parsed key returns a new id); forget = `DELETE /api/memory/{id}` (= `forget_preference`, undo chip). `note:*` facts are shown as notes ("not used for suggestions"). Every write invalidates `["v3","memory"]` and `["v3","home-picks"]` (the server already expires home picks) so the next recommendation uses it.
- **Garden patterns** — inferred facts (`pattern:*` first): "Not me" = `PUT {status:"rejected"}`; rejected ones listed struck through with "That's me" = `PUT {status:"active"}` (409 → "a newer pattern covers this"). Evidence = `evidence_count` only (no other numbers shown). There is no separate "accepted" server state: active = accepted.
- **Location** — `PUT /api/me/location`: `{}` on screen open (refresh, never changes consent); choosing GPS asks the browser first and sends `{consent:"gps", lat, lon}` rounded to 2 decimals only if a fix arrives; `{consent:"ip_only"|"none"}`; `{city}` sets the home city (server keeps consent; never-asked becomes `none`). Response `{location:{city?,state?,country?,region_key?,source?}, action}`; the line shows only resolved fields + source (gps · network · profile); `action.undo` → chip. Consent shown = server `profile.location_consent` (from v1 `GET /api/me`, if the field is present) → last choice on this device (`localStorage biteme.location_consent`) → "not asked". `LocationBoot`: once per tab session, only if this device opted in — gps (permission already granted, never prompts) sends `{lat, lon}`, ip_only sends `{}`.
- **Voice** — options = IDs documented in backend `app/voice/voices.py` (`simran_en_customer` default, `aparna_hi_customer`, `sreejith_ml_customer`, `ipsita_or_customer`) + "Automatic" (no voice_id) + optional `VITE_SIGNATURE_VOICE_ID`/`_LABEL` (Content Studio voice; not listed when unset). Stored in `localStorage biteme.voice_id`; F5 `start` frames carry `voice_id`; an open lounge re-sends `start` on change (event `biteme:voice-changed`). Not written to `profiles.voice_id` (no route exists).
