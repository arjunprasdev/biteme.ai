## BiteMe.ai — Architecture v3.1 (rev B1): Intelligence, Speed and Resilience

Status: proposal for review. v3 dated 27 Dec 2026; **v3.1 revision** aligns v3 with the Sarvam platform (Model APIs, Document AI, Managed Agents, Content Studio). Builds on ARCHITECTURE 2 (current implementation).
Scope markers: **[P1]** first build slice · **[P2]** next · **[P3]** at scale.

### v3.1 changelog

| # | Change | Sections |
|---|---|---|
| C1 | Nutrition agent runs on **Sarvam Managed Agents** (hosted harness), background only | D8, §1, §2.2, §3.5, §11 |
| C2 | **Web search provider decided**: Managed Agents built-in `web_search` with an allowed-domains list | §1, §3.5, §11.3, §12 |
| C3 | Menu pipeline uses **Document AI Extract** (schema, per-field confidence + source location); **Classify** optional gate; Gemma 4 optional fast path | §2.2, §4.2, §5.2 |
| C4 | Router uses **Clef** (Sarvam decision model) or heuristics, replacing Prism; **EmbeddingGemma 2** for embeddings | §1, §2.2 |
| C5 | Voice action policy: **Undo for everything; confirm only irreversible deletion** | §2.3, §6.3 |
| C6 | INDB consumed **directly from its public GitHub repo** (no Anuvaad). USDA licence claims marked **to verify** | D3, §3.1, §12 |
| C7 | Explicit **two-layer harness**: own live harness + Sarvam hosted harness | D9, §2.6 |
| C8 | Voice Lounge is built in-app on Model APIs, **not** Sarvam Voice Agents (Samvaad, telephony). Signature voice from **Content Studio** | §6.1, §6.4 |
| C9 | New §11 Managed Agents setup; open decisions moved to §12; Phase P0 spike added | §10, §11, §12 |
| C10 | **Schema aligned with v1 migrations 001–005**; new migrations 006–008; table-name mapping; build phases moved to BUILD-PHASES.md | §3.3, §10, §13 |
| C11 *(B1)* | **B0 findings merged**: no inbound agent-tools endpoint (worker answers function calls in-stream); router on Decisions API; `bulbul:v4-flash`; realtime STT `/speech-to-text-realtime/ws` + VAD tuning; one Extract job per page; `reasoning_effort: null` on live 105B calls; migration 009 (768-d HNSW); vocab single source `app.domain.vocab` | §1, §2.2, §4.2, §5.2, §6.1, §9, §11, §12, §13 |

> **B0 findings merged in B1 (C11).** Live measurements are still PENDING (B0 spikes not run with a key); numbers in §4.1 remain targets until `HANDOFF-B0` results are filled.

### 0. What changes and what does not

#### 0.1 Invariants kept from v2
- A pick is not a meal log. Only a confirmed meal changes intake or the garden. Silence never imputes intake.
- Nutrition keeps its source (provenance travels through ranking, logging and UI).
- local_date owns the day; eaten_at is the meal time.
- Code decides numbers, filters and ranking; models parse, plan and phrase.
- Safety (G14): 18+, BMR/kcal floors, allergens and diet as hard filters (a match is not a safety guarantee).

#### 0.2 Decisions in v3 / v3.1

| # | Decision | Why |
|---|---|---|
| D1 | **One orchestrator agent + typed tools**, plus **two specialist agents** (Nutrition, Verifier). No agent swarm. | Each extra agent hop adds latency, cost and inconsistency. Tools are faster, testable and auditable. Specialists only where reasoning is long and self-contained. |
| D2 | **Shared, tiered memory service** instead of private per-agent memory. Agents get scoped read views; writes go through a policy. | One truth about the user. Avoids agents disagreeing about preferences. |
| D3 | **INDB (direct from public GitHub repo) + USDA FoodData Central** as the composition base; the "no USDA" rule is retired. *(v3.1: USDA "CC0" claim was from a secondary source — verify per data type, esp. Branded, before launch.)* | Coverage of ingredients, non-Indian dishes and packaged foods. |
| D4 | **Every AI operation is a durable Task** with checkpointed steps in Postgres. | Failures resume from the last good step; the user never loses work. |
| D5 | **Streaming everywhere** (API → UI, STT, LLM, TTS) and **progressive envelopes**. | Perceived latency, not just real latency. |
| D6 | **One Action Registry** used by UI buttons _and_ voice. | Voice can do anything the UI can, with the same validation and undo. |
| D7 | **Postgres-first infrastructure** (queue, cache tables, pgvector) with clear upgrade points (Redis, workflow engine). | Fits a 2-person team today; scales by swapping adapters. |
| D8 *(v3.1)* | **Nutrition agent hosted on Sarvam Managed Agents**; calls our function tools; never on the user-waiting path. | Built-in web search (domain-limited), sessions, knowledge base, schedules, streaming — no agent infra to run. |
| D9 *(v3.1)* | **Two-layer harness**: our thin live harness in FastAPI for everything the user waits on; Sarvam's hosted harness for background research. | Live path needs latency control, undo and data in our DB; background path benefits from managed tooling. |

### 1. System overview
```mermaid
flowchart TB
  subgraph Client[PWA]
    UI[Screens + Action buttons]
    VL[Voice Lounge: streaming audio, live captions, cards]
    LS[(IndexedDB: drafts, task cursors, cached views)]
    SW[Service worker: shell, push, background sync]
  end
  subgraph Edge[API layer — stateless]
    GW[FastAPI: REST + SSE + WebSocket voice]
    AR[Action Registry]
  end
  subgraph Brain[Intelligence layer — live harness]
    ORC[Orchestrator agent]
    VA[Verifier agent]
    TOOLS[Typed tools: recommend, resolve, log, recall, navigate, ...]
  end
  subgraph Run[Execution]
    TQ[(Task store + queue: ai_tasks / ai_task_steps)]
    WK[Workers: task steps, precompute, reminders]
  end
  subgraph Data[Data]
    PG[(Postgres: app data, food graph, memory, pgvector)]
    KV[(Hot cache: Postgres tables P1 → Redis P3)]
  end
  subgraph Prov[Providers]
    SV[Sarvam Model APIs: Saaras realtime STT, Bulbul TTS bulbul:v4-flash, 105B / 105B Conversations, Decisions API Clef/Prism, EmbeddingGemma 2, Translate, LID]
    DOC[Sarvam Document AI: Extract, Classify]
    MA[Sarvam Managed Agents: Nutrition agent + web_search allow-list + KB + schedules]
    PUSH[Web Push]
  end
  UI --> GW --> AR --> TOOLS
  VL <--> GW
  GW --> ORC --> TOOLS
  ORC --> VA
  TOOLS --> PG & KV & TQ
  WK --> TQ & PG & SV & DOC & MA & PUSH
  MA -. function-call requests in the turn stream .-> WK
  WK -. function-call results .-> MA
  ORC --> SV
```
Layering (extends v2 §1.1):
- **Routes/transport** (REST, SSE, WS) → **Action Registry** → **Tools** → **Services** → **Repositories/Providers**.
- Agents never touch SQL or providers directly; they only call tools. *(B1: the hosted Nutrition agent never calls our API. Its function-call requests arrive inside the turn stream that our worker holds open; the worker runs the tool locally and submits the result — §11.3.)*
- UI buttons call the same actions through REST, so UI and voice cannot drift.

### 2. Agents, tools and memory

#### 2.1 Why not one agent per feature

| Option | Latency | Consistency | Debuggability | Verdict |
|---|---|---|---|---|
| Many autonomous agents talking to each other | High (multi-hop) | Low | Hard | No |
| One orchestrator + tools | Low (1–2 model calls) | High | Easy (each tool is a function) | **Default** |
| Orchestrator + few specialists | Medium, only on heavy paths | High | Good | **Use for Nutrition + Verifier** |

#### 2.2 Roster

| Component | Kind | Model | Runs on | Responsibility | Typical latency |
|---|---|---|---|---|---|
| **Router** | Classifier | Heuristics first; **Decisions API** (`POST /v2/systemone`, Clef/Prism: typed choices + probabilities) if it passes the router eval; 105B fallback | Live | Fast intent + slot hints; decides "tool directly" vs "orchestrator" | < 150 ms |
| **Orchestrator** | Agent (tool calling) | sarvam-105b-conversations for voice/chat, sarvam-105b for complex planning | Live | Plans, calls tools (in parallel when independent), phrases replies | 0.6–2 s |
| **Nutrition agent** | Specialist agent | sarvam-105b | **Sarvam Managed Agents** | Resolves unknown dishes: retrieve references → build recipe → map ingredients; never outputs numbers | 1–6 s+, async |
| **Verifier agent** | Rules + LLM critic | Code first; 105B only on flagged items | Live | Checks every recommendation/answer before it is final | 5–50 ms rules; +0.5–1 s critic when flagged |
| **Menu reader** *(v3.1)* | Document pipeline | Document AI **Extract** (+ optional **Classify**; optional **Gemma 4** image fast path) | Worker | Structured menu items with per-field confidence | async, streamed |
| **Embedder** *(v3.1)* | Function | **EmbeddingGemma 2** | Live + batch | Dish/ingredient/memory vectors for pgvector | batch / < 200 ms |
| **Narrator** | Function | 105B / templates | Live | Reasons, speech text, translations | streamed |

Model IDs as listed in Sarvam's Token Factory catalogue; confirm exact identifiers, context window, tool-calling and structured-output support in Phase P0.

**Fast path rule:** if the router is confident and the request maps to one tool (e.g., "log 2 idli", "open today", "how much protein is left"), call the tool directly and use a template reply — no orchestrator round trip.

#### 2.3 Tool contract
```python
class Tool(Protocol):
    name: str                      # "recommend_meals"
    input_model: type[BaseModel]   # validated args
    output_model: type[BaseModel]  # typed result (numbers live here)
    risk: Literal["read", "reversible_write", "confirm_write"]
    idempotent: bool
    timeout_ms: int
    async def run(self, ctx: ToolContext, args) -> ToolResult: ...
```
- ToolContext carries user_id, task_id, step_id, locale, memory view, deadline.
- risk drives confirmation (§6.3). *(v3.1: `confirm_write` is reserved for irreversible deletion only.)* idempotent + idempotency key make retries safe (§5).
- Tool results are stored as task step outputs, so a resumed task does not call them again.

#### 2.4 Tool catalogue (first set)

| Area | Tools |
|---|---|
| Recommendation | recommend_meals(anchor?, slot?, constraints, context), make_it_fit(dish), compare(a,b), what_if(items) |
| Nutrition | resolve_nutrition(dish, portion, place?), explain_dish(dish) |
| Menu | start_menu_review(images\|text), verify_menu(items) |
| Intake | draft_log(text), confirm_log(draft_id), delete_meal(id), get_day(date) |
| Follow-ups | list_followups(), answer_followup(id, items), dismiss_followup(id) |
| Memory | recall(query), my_patterns(context?), remember_preference(fact) |
| Profile | get_profile(), update_goal(type\|targets), set_quiet_hours() |
| App | navigate(screen, params), open_camera(), undo(action_id) |
| Agent-facing *(v3.1, internal only)* | lookup_indb, lookup_usda, map_ingredients, compute_nutrition, submit_food_record (§11.3) |

#### 2.5 Memory: one service, four tiers

| Tier | Content | Store | Lifetime | Who writes |
|---|---|---|---|---|
| **Working** | Current conversation turns, references ("the second one"), open drafts, task cursor | conversation_state (Postgres; Redis at P3) + client IndexedDB mirror | Session (resumable 24 h) | Orchestrator, tools |
| **Episodic** | What happened: meals, recos shown/chosen, follow-ups, voice turns summaries | Existing tables + interaction_log | Long | Services (facts only) |
| **Semantic (user)** | Preferences, dislikes, routines, Food DNA, context preferences | user_memory (fact, source, confidence, evidence_ids, status) + habit_profiles | Long, editable | Policy-gated (below) |
| **Knowledge** | Food graph: ingredients, dishes, recipes, nutrients, sources | Food graph tables + pgvector | Global | Offline pipelines, Nutrition agent |

**Write policy for semantic memory**
- _Stated_ facts ("I don't eat mushrooms") → stored immediately, confidence=1, shown in My profile, editable.
- _Inferred_ facts → only from the deterministic habit builder with evidence thresholds; never from a single LLM guess.
- Users can view, correct and delete any memory; a rejected inference never nudges ranking (same rule as v2 Food DNA feedback).

**Read views per agent**
- Orchestrator: working + summary of semantic + today context.
- Nutrition agent: knowledge only (no personal data → cacheable globally). *(v3.1: required, because it runs on an external hosted runtime.)*
- Verifier: the response + the user's hard constraints (diet, allergens, avoided foods).

#### 2.6 Harness *(v3.1)*
Agent = model + harness. The harness is everything around the model: loop, tools, state, memory, context management, guardrails, approvals, tracing. An **evaluation harness** is the separate offline rig that replays scenarios and scores results (§3.6, §8).

| Layer | Harness | Owns |
|---|---|---|
| Live (Voice Lounge, Cook, Eat Out, logging, Today, Garden) | **Ours** (FastAPI) | Router, orchestrator loop, Action Registry, verifier, memory, task engine, undo |
| Background (Nutrition research, estimate upgrades, nightly precompute) | **Sarvam Managed Agents** | Research loop, web search, sessions, KB, schedules |

Live-harness rules:
- Max 6 model steps per turn; then return best partial + clarify.
- Context compaction above a token budget (summarise older turns into working memory).
- Checkpoint after every tool call (`ai_task_steps`).
- Per-tool timeout with typed fallback (§5.3).
- Guard on every tool call: diet/allergen/policy checks before execution.
- Trace every step: task_id, step, model, tokens, latency, cost.

### 3. Food knowledge base: INDB + USDA

#### 3.1 Sources and roles

| Source | Licence | Role in BiteMe |
|---|---|---|
| **INDB** (1,014 Indian recipes; ~1,095 ingredient items), **consumed directly from the public GitHub repo** | Open access; ingredient layer derives from IFCT. *Repo licence and IFCT product-use terms to verify before commercial launch* | Indian recipes and the primary Indian ingredient table |
| INDB repo extras: US_fct.xlsx, UK_fct.xlsx, USDA_nrf.xlsx | As published | Gap-fill ingredients; **nutrient retention factors** for cooking |
| **USDA FDC Foundation Foods + SR Legacy** | Public domain per secondary source — **verify** | Ingredient composition gap-fill (global ingredients) |
| **USDA FNDDS** | **Verify** | Ready-made _mixed dishes_ (pasta, noodles, sandwiches…) for non-Indian requests |
| **USDA Branded Foods** | **Verify** (no brand endorsement implied) | Packaged products by name/barcode |
| Menu-declared kcal | — | Highest trust for that restaurant item |
| Web (Managed Agents `web_search`, allow-listed domains) | Per site | Brand-published nutrition; recipe references for unknown dishes |

#### 3.2 Ingredient precedence (when the same ingredient exists in several tables)
```
IFCT (when licensed) > INDB ingredient layer > USDA Foundation > USDA SR Legacy > UK CoFID
```
Each ingredient_nutrients row keeps source_id; the resolver records which one it used.

#### 3.3 Food graph schema (Postgres)

| Table | Key columns |
|---|---|
| ingredients | id, canonical_name, aliases[], food_group, allergen_classes[], diet_flags, embedding |
| ingredient_nutrients | ingredient_id, source_id, per_100g jsonb, retention_profile |
| dishes | id, canonical_name, aliases[] (multilingual), family, role (main/carb_base/side/accompaniment/beverage/dessert/ingredient/condiment), course, cuisine, regions[], seasons[], embedding |
| recipes | id, dish_id, origin (indb/fndds/derived/user), servings, cooked_weight_g, method_tags[], confidence, version, sources[] |
| recipe_ingredients | recipe_id, ingredient_id, grams_raw, mapping_confidence |
| products | id, brand, name, barcode, per_serving jsonb, source_id (USDA Branded / declared / web) |
| sources | id, type, publisher, url, licence, retrieved_at |
| nutrition_resolutions | key(dish/product, portion, place), range jsonb, provenance_chain jsonb, confidence, expires_at |
| meal_templates | template, slots (main, carb_base, side…), cuisine, slot_of_day |
| trusted_domains *(v3.1)* | domain, category, region_key, active — synced to the agent's web_search allow-list |
| nutrition_rules *(v3.1)* | key, value jsonb, version — density bounds, portion standards, yield factors; also uploaded to the agent KB |

The existing foods / food_ingredients tables become a **compatibility view** over dishes + recipes during migration, so v2 code keeps working.

> **v3.1 alignment:** superseded by §13 — `foods` *is* the dish table (extended in place, no view), `sources` is named `nutrient_sources`. Physical DDL lives in `migrations/007_food_graph.sql`.

#### 3.4 Nutrition Resolver (replaces "estimate if unmatched")
```
declared → INDB recipe → USDA FNDDS dish / Branded product → web_published (brand/restaurant)
        → derived (AI recipe from references, computed from ingredient table) → estimate (last resort)
```
- Numbers are **always computed by code** from ingredient grams × composition × retention/yield, except declared/published panels.
- Output is a **range + confidence** (self-consistency across 3 recipe drafts; tight spread → point value).
- Results are cached in nutrition_resolutions and promoted to recipes(origin=derived) with versioning.
- New provenance values: usda, web_published, derived (+ existing declared, indb, demo, estimate, user).
- *(B2 implementation)* For a matched dish the resolver uses the **published** INDB/FNDDS values first (they are the dataset's own computed numbers) and computes from the recipe only when a dish has no published values and ≥ 85 % of raw grams have composition data. A dish below the 0.84 match score is never given a neighbour's numbers; embeddings only pick the family prior for the estimate. Contract: CONTRACTS §6.

#### 3.5 Nutrition agent loop (unknown dish) — on Managed Agents
- Retrieve: similar dishes (pgvector) and INDB/FNDDS neighbours via `lookup_indb` / `lookup_usda` function tools; top web recipe pages via built-in **`web_search` (allow-listed domains)**, with URLs.
- Draft ×3: JSON recipe restricted to known ingredient IDs (constrained list ~50 candidates from `map_ingredients`).
- Merge: median grams; spread → confidence.
- Compute: code calculates nutrients with retention + yield (`compute_nutrition` — the agent never states numbers).
- Check: density bounds, name↔ingredient consistency ("paneer tikka" must contain paneer), portion sanity — enforced in `submit_food_record` by our verifier.
- Persist with sources; return. Runs **async** unless the caller can wait. Managed Agent session id stored in the task step for inspection/resume.

#### 3.6 Accuracy harness
- Hold-out INDB and FNDDS dishes → rebuild with the agent → compare kcal/protein error and ingredient overlap.
- Gate releases on these numbers; record per-version results. *(v3.1: a new Managed Agent version is deployed only after this suite is green.)*

### 4. Speed: latency budgets and UX choreography

#### 4.1 Budgets (perceived)

| Interaction | Target |
|---|---|
| Tap → visible response | < 100 ms (optimistic UI) |
| Home "What should I eat next?" | **0 ms** from warm cache; refresh in background |
| Cook at home / Eat Out first content | < 1 s (first card or skeleton with real context) |
| Full ranked result | < 3 s typical; never blocks earlier content |
| Voice: end of speech → first audio | < 1.2 s |
| Log confirm | instant (optimistic), reconciled in background |

#### 4.2 Engineering techniques

| Technique | Where |
|---|---|
| **Precompute** next picks on app open, slot change, after each log; store in home_picks_cache | Home |
| **Prefetch** likely next screens (Today after log, follow-up detail when a push arrives) | Client |
| **Progressive envelope over SSE**: context → skeleton(n) → item(best#1) → … → reasons → verified | Cook, Eat Out, Voice cards |
| **Parallel tool calls** inside the orchestrator | Assistant |
| **Fast path** (router → tool → template) | Common voice/text commands |
| **Global caches**: dish resolutions, menu extraction by image hash, translations | Nutrition, menu |
| **Streaming STT/TTS**: Saaras realtime (`/speech-to-text-realtime/ws`, VAD silence tuned) and Bulbul `bulbul:v4-flash` streaming | Voice Lounge |
| **Async heavy work** (web research, recipe derivation on Managed Agents) with provisional values and live upgrade | Nutrition |
| **Optional menu fast path** *(v3.1)*: Gemma 4 image read streams a provisional item list while Document AI Extract produces the authoritative one (adopt only if P0 spike shows a gain) | Eat Out |
| Smaller/faster model for conversation (sarvam-105b-conversations), full model for complex planning | Orchestrator |
| **`reasoning_effort: null`** on every live-path `sarvam-105b` call (reasoning is on by default and billed as output tokens); enable only for offline planning/evals *(B1)* | All live LLM calls |

#### 4.3 UX choreography (masking without lying)
Rules: animations reflect **real** steps from the task stream; never fake progress; always show something useful while waiting.

| Wait | Visual | Copy (from real step events) |
|---|---|---|
| 0–300 ms | Pressed-state + mascot "attentive" | — |
| 300 ms–1.5 s | Skeleton cards shaped like the result; context chip ("~560 kcal left for dinner") appears first | "Checking today's numbers…" |
| 1.5–4 s | Cards fill one by one (Best #1 first), mascot "thinking" | "Comparing 23 dishes for your protein goal…" |
| > 4 s | Usable partial result + "refining" shimmer on uncertain values | "Refining 2 estimates from recipes online" |
| Background (web research) | Values upgrade in place with a subtle pulse; source chip changes | "Updated from <source>" |

Voice-specific: an immediate earcon + short acknowledgment spoken from a cached TTS clip ("Sure, one sec") while the real answer is computed; then streamed sentence-by-sentence speech while cards build.

### 5. Resilience: durable AI tasks

#### 5.1 Task model
```
ai_tasks(id, user_id, kind, status, input, cursor, result, error, idempotency_key, created_at, updated_at, expires_at)
ai_task_steps(task_id, step_no, name, status, input_hash, output, attempts, started_at, finished_at)
```
- Kinds: menu_review, menu_rank, home_reco, resolve_dish, voice_turn, log_draft, followup_answer.
- Status: queued → running → (waiting_user) → succeeded | partially_succeeded | failed | cancelled.
- Each step stores its output. On retry the runner **skips succeeded steps** (same input_hash) and continues from the cursor.

#### 5.2 Example: menu review (4 photos)

| Step | Output saved | If it fails |
|---|---|---|
| 0. classify_page[1..4] *(optional, v3.1)* — Document AI Classify | menu / not-menu per page | Not-menu pages skipped with a friendly note |
| 1. extract_page[1..4] (parallel) — **Document AI Extract** with menu schema *(v3.1, replaces ocr_page + structure_items; B1: **one Extract job per page** because Extract merges multi-file jobs into one result; `Idempotency-Key = {task_id}:{page_no}`; job id saved in `ai_task_steps.external_ref` before polling)* | items[{name, section, price, currency, declared_kcal?, veg_flag?, description?}] with per-field confidence + source location (cached by image hash) | Other pages continue; page marked failed with retry button; fall back to Parse text for manual pick |
| 2. user_edits (waiting_user) | the user's corrected list — low-confidence fields highlighted; also mirrored in IndexedDB | Nothing lost on reload; banner "Continue your menu" |
| 3. resolve_nutrition[items] | per-item resolutions | Unresolved items ranked with labelled estimates; upgraded later |
| 4. rank + verify | envelope | Deterministic rank still returned if verifier LLM fails (flagged) |

#### 5.3 Mechanisms
- **Idempotency keys** on every write action (client-generated UUID) → double taps and retries never double-log.
- **Outbox** table for side effects (push, analytics, *Managed Agent calls*) written in the same transaction as state changes.
- **Circuit breakers + timeouts** per provider; fallbacks: heuristic router, template replies, cached TTS, text-only voice.
- **Client continuity**: drafts and task cursors in IndexedDB; on app open, GET /api/tasks/active restores in-flight work ("You were reviewing a menu — continue?").
- **Background Sync** (service worker) replays queued confirmed writes after connectivity returns.
- Workers claim steps with FOR UPDATE SKIP LOCKED (same pattern as reminders) → safe across instances.

### 6. Voice Lounge v3: do almost everything by voice

#### 6.1 Pipeline (streaming, full duplex)
Built in-app on Sarvam Model APIs (Saaras realtime STT at `/speech-to-text-realtime/ws` → router (Decisions API) / orchestrator on sarvam-105b-conversations → Bulbul `bulbul:v4-flash` streaming TTS; Malayalam/Odia fall back to `bulbul:v3`). *(B1: the default 1,000 ms VAD silence would consume most of the 1.2 s budget — tune `silence_duration_ms` ≈ 500–700 ms or end turns from client VAD; final value from s05.)* *(v3.1: Sarvam Voice Agents / Samvaad targets telephony; not used for the in-app Lounge. Revisit only for a future "call BiteMe" phone line.)*
```mermaid
sequenceDiagram
  participant U as User
  participant C as Client (mic, captions, cards)
  participant V as Voice gateway (WS)
  participant S as Saaras realtime STT
  participant O as Router/Orchestrator
  participant T as Tools
  participant B as Bulbul streaming TTS
  U->>C: speaks
  C->>V: PCM frames
  V->>S: stream
  S-->>C: partial captions (live)
  S-->>V: final transcript (VAD end)
  V->>O: transcript + working memory
  O-->>B: quick ack (cached)
  O->>T: tool calls (parallel)
  T-->>C: card events (progressive)
  O-->>B: reply sentences (streamed)
  B-->>C: audio chunks (play as they arrive)
  U-->>C: barge-in (speaks) → stop playback, new turn
```

#### 6.2 Capabilities
- **Everything in the Action Registry is voice-callable**: recommend, scan menu (opens camera), log/confirm/delete meals, answer follow-ups, change goal, set quiet hours, navigate, ask "what did I eat in Goa".
- **Conversational references** via working memory: "the second one", "make it half", "actually lunch, not dinner", "undo".
- **Multilingual**: reply language follows the user's choice/Auto; numbers and dish names normalised (Translate, Transliterate, Language ID for typed input).
- **Screen co-pilot**: voice actions update the visible UI (navigate, highlight, open sheet), so voice and touch can be mixed mid-task.

#### 6.3 Safety of voice actions *(v3.1: no voice-only vs UI-only split; same policy everywhere)*

| Risk | Behaviour |
|---|---|
| read | Execute immediately |
| reversible_write (log a meal, choose a dish, **change goal/targets**, reminders, quiet hours) | Execute, speak a short confirmation, show **Undo** for 10 s (also "undo that" by voice) |
| confirm_write (**irreversible deletion only**: delete history, delete account data) | Ask for explicit "yes" (voice or tap) |

Low-confidence transcripts (STT confidence or router probability below threshold) → read back and ask one clarifying question.

#### 6.4 Voice identity *(v3.1)*
- Pick a signature mascot voice from the **Content Studio** voice library, or create an instant clone (only with the voice owner's explicit consent); use the same voice in Bulbul v4 at runtime.
- Pre-render acknowledgment clips per supported language for the < 1.2 s first-audio budget.
- Mascot (2D blob) states bound to real events: listening (mic level), thinking (task steps), speaking (TTS amplitude).

### 7. Personal intelligence (direction, not all at once)

#### 7.1 Meal context captured at log time (new columns on meal_logs)
daypart, day_type (weekday/weekend/festival), season (regional map), place_context (home city/travelling + city), channel (cooked/ordered/eat-out/packaged), company (optional chip), occasion (optional).

#### 7.2 Context preferences
- preference_stats(user, context_key, family|dish, count, smoothed_score, evidence_ids), recomputed by the deterministic habit builder.
- Shrinkage toward the user's global behaviour; minimum support (e.g., ≥3 occurrences across ≥2 weeks; seasons need >1 season).
- Ranker adds **context_fit** as one weighted feature (never a filter) and explains it with evidence.

#### 7.3 Phases

| Phase | Context | Example pattern |
|---|---|---|
| P2 | daypart, day_type, channel | "Late-night snacks are usually sweet" |
| P2 | season (+ regional priors at cold start) | "Monsoon evenings → chai + fried snack" |
| P3 | travel | "When travelling you pick local thalis" |
| P3 | company/occasion | "With guests you order biryani + starters" |

### 8. Scale and operations

| Concern | P1 (now) | P3 (scale) |
|---|---|---|
| API | Stateless FastAPI, 1–2 instances | Horizontal autoscale; voice gateway as separate service |
| Queue/tasks | Postgres tables + SKIP LOCKED | Redis/arq or a workflow engine; same task model |
| Hot cache | Postgres cache tables | Redis (picks, resolutions, rate limits, conversation state) |
| Search | pg_trgm + pgvector (EmbeddingGemma 2) | Same; partition/HNSW tuning |
| Reads | Primary | Read replica for history/timeline |
| Observability | Structured logs with task_id/step_id; Managed Agent session ids linked | Traces per task, token/cost per tool, latency SLO dashboards |
| Quality | Accuracy harness (§3.6) + recommendation rule tests + router eval | Nightly evals, prompt/model/agent-version pinning, A/B flags |
| Cost | Caching, fast path, async research | Per-user budgets, model routing by complexity |
| Limits | Per-user rate limit on AI routes | Quotas, abuse detection |

### 9. API additions

| Method | Path | Purpose |
|---|---|---|
| POST | /api/assistant/turn | Text turn → SSE stream of events (ack, tool_started, card, text_delta, final) |
| WS | /api/voice/stream | Full-duplex voice: audio up; captions, cards, audio down |
| GET | /api/tasks/active | In-flight tasks for resume |
| GET | /api/tasks/{id}/events | SSE progress for a task |
| POST | /api/tasks/{id}/resume · /cancel | Control |
| POST | /api/actions/{name} | Execute a registry action (UI path), idempotency-key header |
| POST | /api/actions/{id}/undo | Undo a reversible action |
| GET/PUT/DELETE | /api/memory | View, correct, delete user memory |
| GET | /api/home-picks | Precomputed picks (replaces process-local preview cache) |

Existing v2 routes stay; they become thin wrappers over actions.

*(B1: there is **no** `/internal/agent-tools/*` route. Managed Agents function tools execute inside our worker — §11.3. Canonical route list: `docs/CONTRACTS.md` §4.5.)*

### 10. Migration plan

> **v3.1:** the executable plan is `BUILD-PHASES.md` (backend B0–B9, frontend F1–F7). The table below is kept as the conceptual mapping: P0→B0, P1a→B3, P1b→B2, P1c→B3/B4, P1d→B5, P2a→B4/B7, P2b→B6, P2c→B8, P3→B9+.

| Phase | Build | Exit criteria |
|---|---|---|
| **P0** *(v3.1, ½ day)* | Spike: model IDs, tool calling + structured output on 105B / 105B Conversations, Clef behaviour, Document AI Extract limits on menu photos, Managed Agents custom-tool registration, Saaras/Bulbul streaming latency | Written spike notes with measured latencies; go/no-go on Clef and Gemma fast path |
| **P1a** | Task store + runner; idempotency keys; IndexedDB drafts; resume banner | Kill the API mid-menu-review → user resumes at the edit step |
| **P1b** | Food graph tables; INDB (GitHub) + USDA (Foundation, SR Legacy, FNDDS, Branded) import; resolver ladder; compatibility view | ≥90% of test dishes resolve without estimate; accuracy harness baseline recorded |
| **P1c** | Action Registry + tool layer; router fast path; progressive SSE envelopes; precomputed home picks | Home instant; first card < 1 s on Cook |
| **P1d** *(v3.1)* | Menu review on Document AI Extract (+ Classify) | 4-photo menu → editable list with confidence highlights |
| **P2a** | Orchestrator with tool calling; working memory; voice WS with streaming STT/TTS, barge-in, undo; signature voice | Voice can complete: recommend → choose → log → undo |
| **P2b** | Nutrition agent on **Managed Agents** (web_search allow-list, function tools, KB, schedules), verifier critic, meal composer + anchor arranger | Unknown dish → sourced record end-to-end; verifier pass rate tracked; anchor-first rule enforced |
| **P2c** | Meal context columns + context preferences (daypart, day_type, season) | Patterns shown with evidence; feedback respected |
| **P3** | Redis, workflow engine, replicas, travel/company contexts, evals at scale | SLOs met under load test |

### 11. Nutrition agent on Sarvam Managed Agents *(v3.1)*

#### 11.1 Agent definition (sketch)
```python
from sarvam_managed_agents import SarvamManagedAgents, AgentSpec

sarvam = SarvamManagedAgents()          # reads SARVAM_API_KEY
spec = AgentSpec(
    name="biteme-nutrition-research",
    instructions=NUTRITION_AGENT_PROMPT,  # §11.5
    # model: sarvam-105b  — confirm field name in P0
    # settings.builtin_tools: §11.2
)
sarvam.agents.apply(spec)               # create/update + make live (after eval gate, §3.6)
```
Per resolve_dish task:
```python
session = agent.sessions.create()
with session.turns.stream(input=json.dumps(job)) as stream:   # job = {dish, region, portion}
    for ev in stream:
        tasks.record_event(task_id, ev)                        # checkpoint + forward progress to UI
        # B1: a turn that ends with data-function-call-request is answered HERE (worker-local):
        #   run the named tool from §11.3, submit results, continue streaming. Exact SDK method from s07.
```
Store session.id in `ai_task_steps.external_ref` (set before streaming, so a crashed worker can re-attach).

#### 11.2 Built-in tools
```json
"builtin_tools": {
  "web_search": { "allowed_domains": ["<synced from trusted_domains>"] },
  "sandbox": false,
  "code_mode": false,
  "todo": true,
  "schedules": true,
  "clarify": false,
  "subagents": false
}
```
- clarify off: a background agent never blocks on a user.
- sandbox off: numbers are computed by our API, not in the agent sandbox.

#### 11.3 Function tools (executed by our worker)

| Tool | Input | Output |
|---|---|---|
| lookup_indb | dish/ingredient name, region | candidates + ids + scores |
| lookup_usda | ingredient/dish name | candidates + FDC ids + scores |
| map_ingredients | recipe draft | per-ingredient candidate rows; unmapped list |
| compute_nutrition | mapped ingredients + servings | per-portion range (deterministic) |
| submit_food_record | dish, region, recipe, mapping, sources[] | accepted / rejected with reasons (runs §3.5 checks) |

*(B1)* Registered on the agent as **function tools**; Sarvam does not call us. The agent's streamed turn ends with a function-call request; the `resolve_dish` worker executes the tool in-process against the food graph and submits the result. No inbound endpoint, no agent token. The worker still enforces the privacy rule: tool inputs/outputs carry no user identifiers (jobs contain only dish, portion, region_key). Exact SDK submit method: pending s07.

#### 11.4 Knowledge base and schedules
- KB: upload `nutrition_rules` (portion standards, density bounds, yield factors, combo rules); versioned with the table.
- Schedule: nightly precompute of top-N dishes per active city lacking a non-estimate record.

#### 11.5 Prompt contract
Draft recipes only; never state nutrient numbers; always call compute_nutrition; pick ingredients only from map_ingredients candidates; cite every web source; finish with submit_food_record.

### 12. Open decisions
- ~~Web search provider for the Nutrition agent.~~ **Decided (v3.1):** Managed Agents `web_search` with allow-list (§11.2).
- INDB repo licence and IFCT product-use permission (NIN) before commercial launch. *(v3.1: Anuvaad not in scope.)*
- USDA FDC terms per data type (esp. Branded) and attribution text — verify from USDA directly.
- Voice gateway hosting (same service vs dedicated) once streaming is built.
- ~~Which actions are confirm_write vs reversible_write.~~ **Decided (v3.1):** confirm only irreversible deletion (§6.3).
- Router on Decisions API (Clef vs Prism) — adopt after the router eval (B4); heuristics remain the fallback.
- Managed Agents: session data retention, hosting region. *(Custom-tool auth resolved in B1: not needed — tools run in our worker.)*
- Document AI: per-job image limits and completion mechanism (poll vs webhook).
- Initial trusted_domains list per launch city.

### 13. Schema alignment with v1 migrations (001–005) *(v3.1)*

Principle: **extend v1 tables in place; never rename or drop**. v1 code keeps working at every step. Run order: 001 → 002 → 003 → 004 → 005 → **006 → 007 → 008 → 009**; all idempotent (B1 verified: applied twice on PostgreSQL 16.2 + pgvector 0.6.2 with a Supabase shim; Supabase itself pending).

#### 13.1 Name mapping (v3 concept → physical table)

| v3 concept | Physical (v1 + v3.1) | Notes |
|---|---|---|
| dishes | **public.foods** (bigserial) | + role, cuisine, family, course, seasons, source_id, confidence, version, updated_at |
| raw recipe lines | **public.food_ingredients** | kept; + ingredient_id link |
| sources | **public.nutrient_sources** | datasets *and* individual web pages; licence_status; web pages unique by URL |
| ingredients / ingredient_nutrients / recipes / recipe_ingredients / products / nutrition_resolutions / meal_templates | same names (007) | recipes versioned, one active per (food, origin) |
| embeddings | **public.food_embeddings** | untyped `vector`; `dims` must equal `vector_dims(embedding)`; HNSW partial expression index `embedding::vector(768) WHERE model='embeddinggemma-2'` in 009 — queries must use the same expression (768 documented; s03 confirms) |
| ai_tasks / ai_task_steps | same (006) + **ai_task_events** | events give SSE replay (Last-Event-ID) |
| outbox | same (006) | service-only |
| action registry log / undo | **public.action_log** | idempotency unique per user |
| conversation_state / interaction_log / user_memory | same (006) | |
| preference_stats / home_picks_cache | same (008) | |
| user location | **public.user_locations** + profiles.location_consent/home_city/home_country | rounded coordinates only |
| eval results | **public.eval_runs** (008) | service-only |

#### 13.2 Changes to existing v1 tables

| Table | Change | Migration |
|---|---|---|
| menu_items, reco_items, meal_log_items | provenance check + `usda`, `web_published`, `derived` | 006 |
| foods | source check + `usda`, `web_published`, `derived`, `user` | 006 |
| menu_scans | status + `classifying`, `extracting`, `reviewing`, `partially_done` | 006 |
| meal_logs | source + `assistant`; context columns (daypart, day_type, season, place_region_key, is_travel, channel, company, occasion, action_id) | 006, 008 |
| menu_items | resolution_id, page_no, extract_confidence, source_location, veg_flag, user_edited | 007 |
| reco_items | resolution_id, is_anchor, components, nutrition_range, sources | 007 |
| meal_log_items | resolution_id, sources | 007 |
| profiles | location_consent, home_city, home_country, voice_id | 008 |

#### 13.3 Conventions kept from v1
- `user_id → auth.users(id) on delete cascade`; RLS `own_read` select policy; API writes via service connection.
- Reference data world-readable (`ref_read`); service-only tables (outbox, food_embeddings, trusted_domains, eval_runs) have RLS on and no policy.
- `create … if not exists`, guarded `do $$` blocks; constraint names follow `<table>_<column>_check`.
- Domain enums live in **`app.domain.vocab`** (`app.domain.models` re-exports `Provenance`); `tests/test_vocab_constraints.py` checks them against the live CHECK constraints and fails on any unmapped new CHECK.
