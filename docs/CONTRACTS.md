# BiteMe.ai — CONTRACTS (skeleton drafted in B0; **B1 finalises**)

Authoritative list of shared interfaces. Every phase must obey it and append to it when it adds an interface.
Status markers: **[draft-B0]** proposed, not yet implemented · **[final-Bn]** implemented in phase n.

## 1. Router intents [draft-B0]
Used by the router (heuristics → Clef/Decisions API if B0 = GO → sarvam-105b fallback) and by the eval set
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
| smalltalk | greeting / unrelated | template reply | read |

`confirm_write` is reserved for irreversible deletion (account/history wipe) — no intent above uses it.
`delete_meal` is a soft delete in v2, therefore reversible.

## 2. Provenance [draft-B0 → final in B1]
`declared | indb | usda | web_published | derived | demo | estimate | user` — must equal
`app.domain.models.Provenance` and the check constraints in `migrations/006_v3_runtime.sql`.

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

## 4. Event envelope, cards, Nutrition object, Action Registry, routes
To be defined in **B1** (see PHASE-B1 scope). Placeholder headings:
- 4.1 Event envelope `{v:1, task_id, seq, type, ts, data}` and event types
- 4.2 Card payloads
- 4.3 Nutrition object
- 4.4 Action Registry table
- 4.5 Routes
