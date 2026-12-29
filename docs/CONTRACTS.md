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
| TTS streaming | `wss /text-to-speech/ws?model=bulbul:v4-flash&send_completion_event=true`; `config`(language_code, speaker persona id) → `text` → `flush`; audio base64 messages; idle close 60 s (send `ping`); v4 personas `name_lang_style` (e.g. `simran_en_customer`); Malayalam/Odia need `bulbul:v3` | docs: text-to-speech/web-socket |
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
| `card` | SSE + voice WS | `{card: <4.2 payload>}` |
| `text.delta` | SSE + voice WS | `{text}` |
| `value.upgraded` | SSE + voice WS | `{resolution_id, nutrition: <4.3>}` |
| `waiting_user` | SSE + voice WS | `{reason, card?}` |
| `task.finished` | SSE + voice WS | `{status: succeeded|partially_succeeded, result_ref?}` |
| `task.failed` | SSE + voice WS | `{error:{code,message,retryable}}` |
| `caption.partial` | voice WS | `{text, lang?}` |
| `caption.final` | voice WS | `{text, lang, confidence}` |
| `tts.start` | voice WS | `{utterance_id, text}` |
| `tts.end` | voice WS | `{utterance_id, interrupted}` |
| `barge_in` | voice WS | `{} (client → server)` |
| `ui.navigate` | voice WS | `{screen, params?}` |
| `ui.highlight` | voice WS | `{target_id}` |

### 4.2 Card payloads (discriminator `card`)
| Card | Required fields | Notes |
|---|---|---|
| `reco_list` | kind (restaurant\|home), headline, items[`reco_item`] | items already ordered: **anchor first** if the user named a dish, else best → better → good; `excluded[]`, `disclaimers[]` optional |
| `reco_item` | title, tier, rank, components[≥1], nutrition | **combo** (e.g. dal + rice + salad); `components[].role` ∈ `FoodRole`; `is_anchor`, `reasons[]`, `tweaks[]` |
| `menu_items_review` | scan_id, pages[{page_no,status,error?}], items[] | per-field `confidence`, `low_confidence_fields[]`; `provisional=true` while only a fast-path read exists |
| `day_summary` | local_date, totals, targets, remaining | `meals[]` optional |
| `log_draft` | draft_id, items[{name, servings, quantity_g?, nutrition}] | a draft is **not** a log; `confirm_log` writes it |
| `followup` | reminder_id, prompt | `chosen?`, `choices[]` |
| `source_chip` | provenance, label, sources[] | e.g. "INDB · Based on Bengaluru sources" |
| `undo` | action_id, label, expires_at | shown after every `reversible_write` |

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
| `start_menu_review` | read | images: list[upload]?, text: str? | — |  |
| `verify_menu` | read | scan_id: uuid, items: list[MenuItemReview] | — |  |
| `draft_log` | read | text: str, slot: Slot?, local_date: date? | — |  |
| `choose_dish` | reversible_write | session_id: uuid, reco_item_id: uuid | clear the choice on the follow-up reminder |  |
| `confirm_log` | reversible_write | draft_id: str | soft-delete the created meal (deleted_at=now) |  |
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
| GET | `/api/tasks/active` |
| GET | `/api/tasks/{task_id}/events` |
| POST | `/api/tasks/{task_id}/resume` |
| POST | `/api/tasks/{task_id}/cancel` |
| POST | `/api/actions/{name}` |
| POST | `/api/actions/{action_id}/undo` |
| GET | `/api/memory` |
| PUT | `/api/memory/{memory_id}` |
| DELETE | `/api/memory/{memory_id}` |
| GET | `/api/home-picks` |
| PUT | `/api/me/location` |

There is **no** `/internal/agent-tools/*` route: Managed Agents function tools run inside our `resolve_dish` worker (B0 finding, merged in B1).

## 5. Repositories [final-B1]
Synchronous psycopg 3, connection injected (`row_factory=dict_row`); repos never commit — callers own the transaction.

| Repo (`app/db/repos/`) | Tables | Key methods |
|---|---|---|
| `TaskRepo` (tasks.py) | ai_tasks, ai_task_steps, ai_task_events | create (idempotent), claim (`FOR UPDATE SKIP LOCKED`, lease, reclaims expired leases), heartbeat, advance_cursor, start_step (skips succeeded step with same input_hash), finish_step, set_external_ref, retry_later, set_status (terminal guard), resume, cancel, list_active, append_event, events_since, reap_exhausted, purge_expired |
| `OutboxRepo` (outbox.py) | outbox | enqueue (dedupe_key), claim_due, mark_sent, mark_failed (→ dead) |
| `ActionLogRepo` (action_log.py) | action_log | record (returns `(row, created)`), set_result, get, last_undoable, claim_undo (atomic, once), recent |
| `MemoryRepo` (memory.py) | conversation_state, interaction_log, user_memory | get_or_create_conversation, update_working (merge; `None` removes key), log_interaction, recent_interactions, list_facts, get_fact, upsert_fact (returns previous for undo; never re-asserts a rejected inferred fact), set_fact_status |
| `FoodGraphRepo` (food_graph.py) | nutrient_sources, foods, ingredients, ingredient_nutrients, recipes, recipe_ingredients, nutrition_resolutions, food_embeddings, trusted_domains, nutrition_rules | dataset_source, upsert_web_source, is_trusted_domain, find_food_exact, foods_by_family, active_recipe (indb > fndds > user > derived), save_recipe (versioned), ingredient_by_name, ingredient_nutrients, get/put_resolution, upsert_embedding, search_embeddings (009 index), active_rule |
| `ContextRepo` (context.py) | profiles.location_consent, user_locations, preference_stats, home_picks_cache | set_consent (`none` deletes location), upsert_location (2-dp rounding), get_location, replace_preferences, top_preferences (min evidence 3), get/put/invalidate_home_picks; `region_key()` helper |

