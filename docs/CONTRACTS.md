# BiteMe.ai — Contracts (v3.1)

**Status: authoritative from phase B1.** Every phase obeys this file and updates it in the same change that adds or
alters an interface (add a Changelog row). Sources: `ARCHITECTURE.md` (v2, current implementation),
`BiteMe-v3.1-build-pack/ARCHITECTURE-v3.1-intelligence.md` (target), `supabase/migrations/001–008`, and
`docs/handoff/HANDOFF-*.md`.

## 0. Rules
- One name per concept. Every enum in §2 is a `Literal` in [`app.domain.models`](../backend/app/domain/models.py)
  and equals its database check list exactly; [`tests/test_domain_enums.py`](../backend/tests/test_domain_enums.py)
  parses `supabase/migrations` and fails on drift or on a check list without an enum.
- Provider model ids, endpoints and params come from the **Facts table in `docs/handoff/HANDOFF-B0.md`**. Never guess.
- Payload changes are additive. A breaking change bumps the payload's `v` (events, cards).
- Code computes numbers; models parse, plan, draft recipes and phrase. No model-stated nutrient value is stored or shown.
- Every number carries provenance and sources (§5). A pick is not a meal log; only a confirmed meal changes intake.
- Risk policy (v3.1 §6.3): `read` executes immediately · `reversible_write` executes, then offers Undo for 10 s
  (also "undo that" by voice) · `confirm_write` is **only** for irreversible deletion and needs an explicit "yes".
- Migrations: `supabase/migrations/` is canonical (run 001 → 008, all idempotent). The build-pack copies are
  superseded (007 there has a seed bug, fixed in B1).

## 1. Router intents (25) — frozen in B1
Machine-readable copy: [`backend/spikes/data/intents.json`](../backend/spikes/data/intents.json) (descriptions are the
Clef `choice` criteria). Eval set: [`backend/spikes/data/router_eval.jsonl`](../backend/spikes/data/router_eval.jsonl)
(80 utterances, en / Hinglish / Hindi). B4 moves the list into app code; keep both identical until then. Each intent
maps to one Action Registry action (§6). A fast path means router → one action → template reply, without the
orchestrator (v3.1 §2.2); B4 confirms the candidates.

| Intent | Applies when the user… | Action (§6) | Risk | v2 route today | Fast path? |
|---|---|---|---|---|---|
| `recommend_home` | wants ideas to cook / eat at home, or what to eat next | `recommend_meals` | read | `GET /api/home-preview`, `POST /api/home-recommendations` | no |
| `recommend_eat_out` | wants what to order while eating out, without a menu photo | `recommend_meals` (`context: eat_out`) | read | — (new) | no |
| `scan_menu` | wants to scan / photograph a menu | `start_menu_review` | read | `POST /api/menu-review` → `POST /api/verified-menu` | yes |
| `make_it_fit` | names a dish and asks to fit it to the goal / budget | `make_it_fit` | read | — (new) | no |
| `compare` | asks which of two or more dishes is better for them | `compare` | read | — (new) | no |
| `what_if` | asks what eating something would do to today | `what_if` | read | — (new) | no |
| `resolve_nutrition` | asks the nutrients of a specific food and portion | `resolve_nutrition` | read | `POST /api/intake/parse` (partial) | candidate |
| `explain_dish` | asks what a dish is or what is in it | `explain_dish` | read | `GET /api/foods/{food_id}/reference` (partial) | no |
| `draft_log` | says what they ate / asks to log it | `draft_log` (draft only, nothing logged) | read | `POST /api/intake/parse` | yes |
| `confirm_log` | confirms the shown draft | `confirm_log` | reversible_write | `POST /api/meals` | yes |
| `delete_meal` | wants to remove a logged meal | `delete_meal` (soft delete) | reversible_write | `DELETE /api/meals/{meal_id}` | yes |
| `get_day` | asks today's totals / what is left | `get_day` | read | `GET /api/intake/today` | yes |
| `list_followups` | asks for pending check-ins | `list_followups` | read | — (per item: `GET /api/reminders/{rid}`) | yes |
| `answer_followup` | answers a check-in (ate it / ate something else) | `answer_followup` | reversible_write | `POST /api/reminders/{rid}/answer` | no |
| `dismiss_followup` | skips a check-in | `dismiss_followup` | reversible_write | `POST /api/reminders/{rid}/dismiss` | yes |
| `recall` | asks about past meals (day, place, week) | `recall` | read | `GET /api/meals?days=` (partial) | no |
| `my_patterns` | asks about their habits / Garden insights | `my_patterns` | read | `GET /api/habits` | candidate |
| `remember_preference` | states a lasting preference, dislike, allergy or rule | `remember_preference` | reversible_write | — (new: `/api/memory`) | no |
| `get_profile` | asks for their profile, goal or targets | `get_profile` | read | `GET /api/me` | yes |
| `update_goal` | changes goal or a daily target | `update_goal` | reversible_write | `PUT /api/me/profile`, `PUT /api/me/targets` | no |
| `set_quiet_hours` | changes when notifications are allowed | `set_quiet_hours` | reversible_write | `PUT /api/me/profile` (`quiet_start`, `quiet_end`) | candidate |
| `navigate` | asks to open an app screen | `navigate` | read | client only | yes |
| `open_camera` | asks to photograph food / plate (not a menu) | `open_camera` | read | client only | yes |
| `undo` | wants to revert the last action | `undo` | — (runs an inverse) | — (new: `POST /api/actions/{id}/undo`) | yes |
| `smalltalk` | greets, thanks, chats off-topic | — (reply only) | read | `POST /api/voice/text` (smalltalk branch) | template |

v2 voice intents → v3.1: `home_meal` → `recommend_home`, `log_meal` → `draft_log`, `food_question` →
`resolve_nutrition`, `intake_query` → `get_day`, `menu_scan` → `scan_menu`, `smalltalk` → `smalltalk`.

## 2. Enums (`app.domain.models`, equal to the DB check lists)
| Enum | Values | DB column(s) |
|---|---|---|
| `Provenance` | declared, indb, usda, web_published, derived, demo, estimate, user | menu_items / reco_items / meal_log_items / nutrition_resolutions .provenance |
| `FoodSource` | indb, usda, web_published, derived, demo, estimate, user | foods.source |
| `MenuScanStatus` | queued, classifying, reading, extracting, reviewing, matching, ranking, done, partially_done, failed | menu_scans.status |
| `MealLogSource` | manual, voice, followup, reco, assistant | meal_logs.source (`MealLogIn.source`) |
| `TaskKind` | menu_review, menu_rank, home_reco, resolve_dish, voice_turn, assistant_turn, log_draft, followup_answer, precompute_picks, nightly_resolve | ai_tasks.kind |
| `TaskStatus` | queued, running, waiting_user, succeeded, partially_succeeded, failed, cancelled | ai_tasks.status |
| `StepStatus` | pending, running, succeeded, failed, skipped, waiting_user | ai_task_steps.status |
| `OutboxKind` · `OutboxStatus` | push, agent_call, analytics, reminder_schedule, webhook · pending, sending, sent, failed, dead | outbox |
| `ActionRisk` | read, reversible_write, confirm_write | action_log.risk |
| `ActionChannel` | ui, voice, assistant, system | action_log.channel |
| `ConversationChannel` | voice, text | conversation_state.channel |
| `InteractionRole` | user, assistant, tool, system | interaction_log.role |
| `MemoryKind` · `MemoryStatus` | stated, inferred · active, rejected, deleted | user_memory |
| `SourceKind` · `LicenceStatus` | dataset, web_page, menu, brand_label, user · verified, pending, restricted | nutrient_sources |
| `DishRole` | main, carb_base, side, accompaniment, beverage, dessert, snack, ingredient, condiment | foods.role |
| `RecipeOrigin` · `RecipeStatus` | indb, fndds, derived, user · active, superseded, rejected | recipes |
| `ResolutionStatus` | provisional, final | nutrition_resolutions.status (`NutritionFacts.status`) |
| `VegFlag` | veg, nonveg, egg, unknown | menu_items.veg_flag |
| `EmbeddingEntity` | food, ingredient, product, memory | food_embeddings.entity_type |
| `TrustedDomainCategory` | brand, chain_menu, public_database, authority, recipe_publisher | trusted_domains.category |
| `LocationConsent` · `LocationSource` | gps, ip_only, none · gps, ip, profile | profiles.location_consent · user_locations.source |
| `Daypart` | early_morning, morning, midday, afternoon, evening, late_night | meal_logs.daypart |
| `DayType` · `Season` | weekday, weekend, festival · summer, monsoon, post_monsoon, winter | meal_logs |
| `MealChannel` · `MealCompany` | cooked, ordered, eat_out, packaged · alone, family, friends, guests, colleagues | meal_logs.channel · .company |
| `PreferenceSubject` | family, food | preference_stats.subject_type |
| v1 (named in B1) | `GoalType`, `DietPref`, `Sex`, `ActivityLevel`, `Slot`, `Tier`, `RecoKind`, `MealLocation`, `ReminderKind`, `ReminderStatus` | 001–005 |
| Streams (no DB check) | `TaskEventType`, `VoiceEventType`, `CardType` (§3, §4) | — |

UI labels for provenance (F2): declared "Restaurant-declared" · indb "INDB reference" · usda "USDA FoodData Central" ·
web_published "Published by {publisher}" · derived "Computed from a recipe" · demo "Demo value" · estimate "AI
estimate ≈" · user "Your entry". Licence status for INDB and USDA stays `pending` until verified; attribution is always shown.

## 3. Event envelope (`TaskEvent` in `app.domain.models`)
```json
{"v": 1, "task_id": "uuid", "seq": 7, "type": "card", "ts": "2026-12-29T13:05:01.120Z", "data": {}}
```
- `seq` starts at 1 per task, has no gaps, and is the SSE `id`. A reconnect sends `Last-Event-ID: <seq>` and the server
  replays `seq > Last-Event-ID` from `ai_task_events` (`TasksRepo.events_since`). Progress UI binds only to these events.
- Stored in `ai_task_events` (type + data); `v`, `task_id`, `seq`, `ts` come from the row.

| Type (`TaskEventType`) | `data` |
|---|---|
| `task.started` | `{kind}` |
| `step.started` | `{step_no, name}` |
| `step.finished` | `{step_no, name, ms, summary?}` — `summary` is user-facing copy from real work ("Read 23 dishes from page 2") |
| `step.failed` | `{step_no, name, error: {code, message}, retryable}` |
| `ack` | `{text, clip_id?}` — immediate acknowledgement ("Sure, one sec"); `clip_id` = pre-rendered TTS clip |
| `tool.started` | `{call_id, tool, label}` — `label` is user-facing ("Checking today's numbers…") |
| `tool.finished` | `{call_id, tool, ok, ms}` |
| `card` | `{card}` — a §4 card; a card with an existing `id` replaces it in place |
| `text.delta` | `{text, lang}` — reply text streamed sentence by sentence |
| `value.upgraded` | `{card_id, item_id?, resolution_id, nutrition: NutritionFacts, source_chip}` — provisional → final in place |
| `waiting_user` | `{step_no, reason, card_id?}` — e.g. `menu_edits`; the task resumes via `POST /api/tasks/{id}/resume` |
| `task.finished` | `{status: succeeded \| partially_succeeded, result?}` |
| `task.failed` | `{error: {code, message}, resumable}` |

Voice-only (`VoiceEventType`, on `WS /api/voice/stream`; binary WS frames carry TTS audio in the session codec):

| Type | `data` |
|---|---|
| `caption.partial` | `{utterance_idx, text, lang?}` (Saaras `transcript.partial`) |
| `caption.final` | `{utterance_idx, text, lang, lang_confidence?}` (Saaras `transcript.final`) |
| `tts.start` · `tts.end` | `{utterance_id, text?, lang?, voice?}` · `{utterance_id}` (Bulbul audio for one flush) |
| `barge_in` | `{at_ms}` — user spoke during playback; client stops audio, a new turn starts |
| `ui.navigate` | `{screen, params}` |
| `ui.highlight` | `{target_id}` — a card or item id |

## 4. Card payloads (`CardType`)
Every card: `{"type": <CardType>, "id": "<stable id>", "v": 1, ...}`. Numbers are `NutritionFacts` (§5).

| Card | Fields |
|---|---|
| `reco_list` | `kind (home \| restaurant)`, `headline`, `summary`, `expected` (skeleton size), `context {slot, goal_type, remaining: Nutrition}`, `items: [reco_item]` (may start empty and fill), `excluded: [{name, reason}]`, `disclaimers[]`, `session_id?` |
| `reco_item` | `rank`, `tier (best \| better \| good)`, `is_anchor`, `name`, `components: [{name, role: DishRole, food_id?, portion?}]` (a meal combo, never a lone ingredient or condiment), `nutrition` (whole combo), `reasons[]`, `tweaks[]`, `price?`, `food_id?`, `menu_item_id?`, `reco_item_id?`, `resolution_id?`. Order: the named dish (anchor) first, then goal-fitting variants, then others; otherwise Best → Better → Good |
| `menu_items_review` | `task_id`, `scan_id?`, `pages: [{page_no, status: ok \| failed \| not_menu}]`, `items: [{key, name, section?, price?, currency?, declared_kcal?, veg_flag: VegFlag, description?, page_no, confidence: {field: 0..1}, source_location?, user_edited}]`, `low_confidence_below` (0.7). Item fields follow [`menu_extract_schema.json`](../backend/spikes/data/menu_extract_schema.json) |
| `day_summary` | `local_date`, `consumed: Nutrition`, `targets: Targets`, `remaining: Nutrition`, `meals: [{meal_id, slot, eaten_at, kcal, names[]}]` |
| `log_draft` | `draft_id`, `slot`, `local_date`, `eaten_at?`, `items: [{name, food_id?, servings, quantity_g?, nutrition}]`, `total: Nutrition`, `confirm_action: "confirm_log"` |
| `followup` | `reminder_id`, `due_at`, `session_id`, `items: [{id, name}]`, `choices: [ate_it, ate_other, skipped]` |
| `source_chip` | `target_id`, `provenance`, `label` (§2 UI label), `sources: [SourceRef]`, `status: ResolutionStatus` |
| `undo` | `action_id`, `action`, `label`, `expires_at` |

## 5. Nutrition object (`NutritionFacts` in `app.domain.models`)
```json
{"kcal": 360, "protein_g": 18.4, "carbs_g": 22, "fat_g": 21, "fibre_g": 3.1, "sugar_g": 6, "sodium_mg": 640, "sfa_g": 9.2,
 "range": {"kcal": [330, 400]}, "provenance": "derived", "confidence": 0.8, "status": "final",
 "sources": [{"source_id": 41, "kind": "web_page", "title": "Paneer tikka recipe", "url": "https://…", "attribution": "…"}]}
```
Per portion as offered. `range` is null for point values (declared panels). `status: provisional` values are labelled and
upgraded in place (`value.upgraded`). Stored per resolution in `nutrition_resolutions` (`nutrition`, `nutrition_range`,
`sources`, `provenance_chain`).

## 6. Action Registry
One registry for UI (`POST /api/actions/{name}`, `Idempotency-Key` header) and voice/assistant. Every executed write is
logged in `action_log` with the client's idempotency key (a repeat returns the first result, never acts twice). An
inverse is stored as `undo_payload = {"action": "<inverse>", "args": {...}}`; `POST /api/actions/{id}/undo` or the
`undo` action runs it within 10 s, once.

| Action | Risk | Args | Inverse (undo) |
|---|---|---|---|
| `recommend_meals` | read | `{context: home \| eat_out, slot?, anchor?, text?, constraints?: {max_kcal?, cuisine?}}` → task `home_reco` | — |
| `start_menu_review` | read | `{images?: [upload_ref], text?, restaurant_name?, slot?}` → task `menu_review` | — |
| `make_it_fit` | read | `{dish, slot?}` | — |
| `compare` | read | `{dishes: [str] (2–4), portion?}` | — |
| `what_if` | read | `{items: [{name, portion?}], slot?}` | — |
| `resolve_nutrition` | read | `{dish, portion?, place?}` | — |
| `explain_dish` | read | `{dish}` | — |
| `draft_log` | read | `{text?} \| {items: [...], slot?, local_date?, eaten_at?}` → `log_draft` card | — |
| `get_day` | read | `{date?}` | — |
| `list_followups` | read | `{}` | — |
| `recall` | read | `{query, from?, to?, place?}` | — |
| `my_patterns` | read | `{context?}` | — |
| `get_profile` | read | `{}` | — |
| `navigate` | read | `{screen, params?}` | — |
| `open_camera` | read | `{purpose: menu \| plate}` | — |
| `confirm_log` | reversible_write | `{draft_id} \| {slot, items, local_date?, eaten_at?}` | `delete_meal {meal_id}` |
| `delete_meal` | reversible_write | `{meal_id}` (soft delete) | `restore_meal {meal_id}` |
| `choose_dish` | reversible_write | `{reco_item_id, reminder_id?}` (a pick, not a log) | `clear_choice {reminder_id}` |
| `answer_followup` | reversible_write | `{reminder_id, outcome: ate_it \| ate_other \| skipped, items?}` | `reopen_followup {reminder_id, meal_id?}` |
| `dismiss_followup` | reversible_write | `{reminder_id}` | `reopen_followup {reminder_id}` |
| `remember_preference` | reversible_write | `{text, fact_key?, value?}` | `restore_memory {fact_key, previous?}` |
| `update_goal` | reversible_write | `{goal_type?, targets?}` | `restore_goal {previous}` |
| `set_quiet_hours` | reversible_write | `{quiet_start, quiet_end}` (HH:MM) | `set_quiet_hours {previous}` |
| `undo` | — | `{action_id?}` (latest undoable when omitted) | — |
| `delete_history` | confirm_write | `{from?, to?}` | none (irreversible) |
| `delete_account_data` | confirm_write | `{}` | none (irreversible) |

Inverse-only actions (`restore_meal`, `clear_choice`, `reopen_followup`, `restore_memory`, `restore_goal`) are internal:
not routable intents, not shown as buttons. Guards (diet, allergens, policy) run before every action (v3.1 §2.6).

## 7. Routes
v2 routes stay (see `ARCHITECTURE.md` § API) and become thin wrappers over actions. v3.1 §9 adds:

| Method | Path | Purpose | Phase |
|---|---|---|---|
| POST | `/api/assistant/turn` | Text turn → SSE stream of §3 events | B4 |
| WS | `/api/voice/stream` | Full-duplex voice: audio up; captions, cards, audio down | B7 |
| GET | `/api/tasks/active` | In-flight / resumable tasks (`TasksRepo.active_for_user`) | B3 |
| GET | `/api/tasks/{id}/events` | SSE progress with `Last-Event-ID` replay | B3 |
| POST | `/api/tasks/{id}/resume` · `/cancel` | Control | B3 |
| POST | `/api/actions/{name}` | Execute a registry action; `Idempotency-Key` header | B3 |
| POST | `/api/actions/{id}/undo` | Undo a reversible action (10 s) | B3 |
| GET / PUT / DELETE | `/api/memory` | View, correct, delete user memory | B8 |
| GET | `/api/home-picks` | Precomputed picks (`home_picks_cache`) | B8 |
| POST | `/internal/agent-tools/{tool}` | Managed Agent custom-API tools; agent-scoped token; no user identifiers | B6 (if used) |

## 8. Provider contracts (from B0 — measured values pending)
Exact values and sources: `docs/handoff/HANDOFF-B0.md` § Facts. Model APIs authenticate with the
`api-subscription-key` header (browser WebSockets: subprotocol `api-subscription-key.<key>`); Managed Agents use
`Authorization: Bearer <key>` on `https://chat.sarvam.ai`.

| Capability | Contract to code against | B0 status |
|---|---|---|
| Live chat / orchestrator | `POST /v2/chat/completions`, `sarvam-105b-conversations` (32K, no reasoning) | documented; latency pending |
| Planning / critic | same endpoint, `sarvam-105b` (128K; `reasoning_effort: null` = off) | documented; latency pending |
| Tool calling | OpenAI `tools` + `tool_choice` + `parallel_tool_calls` | documented; parallel behaviour pending |
| Structured output | `response_format: {type: json_schema, json_schema: {name, strict, schema}}` | documented; pending |
| Router | `POST /v2/systemone`, model `clef` (or `sarvam-prism`), one `choice` question over §1 intents | go/no-go pending |
| Embeddings | **unknown** — not in the official SDK; B0 spike probes | dimension pending (blocks `009` HNSW index) |
| Streaming STT | `wss://api.sarvam.ai/speech-to-text-realtime/ws`, `saaras:v4`, `language_code=auto` | documented; latency pending |
| Streaming TTS | `wss://api.sarvam.ai/text-to-speech/ws?model=bulbul:v4-flash` (config → text → flush) | documented; latency pending |
| Menu reading | Document AI Extract `POST /doc-ai/v1/job/extract` + poll `…/status` → `…/results`; one job per photo | documented; pending |
| Menu fast path | `gemma4` image input on `/v2/chat/completions` | go/no-go pending |
| Nutrition agent | `sarvam-managed-agents` `AgentSpec` + `@function_tool` (runs in our worker) | spec validated offline; live pending |

Note for B6: `@function_tool` functions execute in the process that runs the turn, so no public endpoint is needed;
a registered Custom API (`POST /v2/custom-apis`) is the alternative that `/internal/agent-tools/{tool}` would serve.

## 9. Agent-facing tools (B6; draft signatures)
`lookup_indb(name, region) → {candidates[{id, name, score}]}` · `lookup_usda(name) → {candidates[{fdc_id, name, score}]}`
· `map_ingredients(ingredients[{name, grams_raw}]) → {mapped[{name, candidates[{ingredient_id, source, score}]}],
unmapped[]}` · `compute_nutrition(ingredients[{ingredient_id, grams_raw}], servings) → per-portion range (code-computed)` ·
`submit_food_record(dish, region, ingredients, sources[]) → {accepted, reasons[]}`. No user identifiers in any input.

## 10. Storage contracts (repositories, B1)
`Repos` ([`app/db/repos/__init__.py`](../backend/app/db/repos/__init__.py)) adds `tasks`, `outbox`, `actions`,
`memory`, `food_graph`, `context`. Every repository method takes an optional `conn`; use
`async with repo.transaction() as conn:` to commit several calls atomically (state change + `outbox.enqueue` +
`actions.record`). Invariants the SQL enforces:

| Repository | Invariant |
|---|---|
| `TasksRepo` | `create` with an idempotency key returns the same task (`created=False`); another user or kind → 409 `idempotency_conflict`. `claim` uses `FOR UPDATE SKIP LOCKED` and a lease; expired leases are re-claimable; `fail_exhausted` fails tasks out of attempts. `start_step` returns **None** when the step already succeeded with the same `input_hash` (reuse its output; never re-run). `checkpoint` stores output and advances `cursor` in one transaction. `set_external_ref` saves a Doc AI job id / agent session id before waiting on it. `append_event` numbers events 1, 2, 3… with no gaps under concurrency. |
| `OutboxRepo` | `enqueue(conn=…)` joins the caller's transaction; `dedupe_key` makes it at-most-once to enqueue; delivery is at-least-once (lease via `available_at`, `release_stuck`); `dead` after `max_attempts`. |
| `ActionLogRepo` | `record` returns None for a reused idempotency key (roll back, return `by_key(...).result`). A `reversible_write` must carry `undo_payload`; a `confirm_write` must not. `claim_undo` marks undone atomically inside the window (default 10 s) — at most once. |
| `MemoryRepo` | Stated facts win; an inferred fact never overwrites an active stated one and is never re-created for a key the user rejected or deleted. Deleting erases text and value (the key remains to suppress re-inference). Working memory expires 24 h after the last turn. |
| `FoodGraphRepo` | Web pages are deduped by URL (`nutrient_sources_web_url`; datasets keyed by `code`). `create_recipe` adds version n+1 and supersedes the active one (one active per food + origin). `put_resolution` never replaces a final value with a provisional one. Cache key: `resolution_key(dish_norm, portion, place, region_key, rules_version)` = sha256 of the normalised parts. Embeddings compare only the same `model` and `dims`. |
| `ContextRepo` | Coordinates are rounded to 2 decimals before storage (never raw GPS). `replace_preference_stats` swaps a user's stats atomically. Home picks expire (`ttl_minutes`) and are invalidated after logs or goal/location changes. |

## Changelog
| Phase | Change |
|---|---|
| B0 | Created: intent list, provider contracts (documented), agent-tool drafts. |
| B1 | Authoritative: enums = DB checks (tested); event envelope + per-type data; cards; `NutritionFacts`; Action Registry with inverses; routes by phase; storage invariants of the six v3.1 repositories; migrations canonical in `supabase/migrations` (007 seed fix). |
