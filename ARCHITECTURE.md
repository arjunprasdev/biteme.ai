# Architecture: Goal-aware Food Companion (HLD + LLD)

Stack: **Python (FastAPI)** backend · **React + Vite + TypeScript** PWA · **Supabase** (Postgres, Auth, Storage, Realtime) · **Sarvam AI** models.
Version 1.0 — 25 Dec 2026. Scope markers: **[MVP]** = build in the hackathon, **[LATER]** = designed now, built after.

**Implementation note (27 Dec 2026):** Sections 0–9 describe the product design and include planned flows.
Sections 10–11 document the running v2 implementation. The numbered Supabase migrations and active backend
repositories are the database contract; do not infer table names or deployed routes from planned examples above.

---

## 0. Decisions that close the gaps in the original flows

| # | Gap in the original flows | Decision |
|---|---|---|
| G1 | Identity model | Supabase Auth with Google, GitHub, or email/password sign-in. Every row is keyed by `auth.users.id`. Backend verifies the Supabase JWT. **[MVP]** |
| G2 | "Current active goal" not defined | `goals` table, **exactly one active goal per user** (partial unique index). Targets (kcal, protein, carbs, fat, fibre) stored on the goal, computed at onboarding, editable. **[MVP]** |
| G3 | "User tracing agent" / "Habit tracker" is one vague agent | Split into **4 components**: Habit Event Log (facts), Habit Profile Builder (deterministic stats), Context Builder (one `UserContext` snapshot for every flow), Insight Generator (LLM, weekly). Only the last uses an LLM. Everything else is testable code. **[MVP except Insights]** |
| G4 | Best/Better/Good has no rule | Deterministic **ranking formula** (§6.3) + Prism goal-fit probability + hard safety filters. Thresholds in config. Excluded items shown collapsed with a reason. **[MVP]** |
| G5 | Multiple menu images, async OCR | `menu_scans` job with per-image rows, parallel OCR, cross-page de-duplication, progress via Supabase Realtime (polling fallback). **[MVP]** |
| G6 | Dish not in dataset | Matching ladder: exact alias → trigram → **Prism choice among candidates (+ "none")** → LLM estimate. Every nutrition value carries a **tier** and confidence. **[MVP]** |
| G7 | No USDA allowed | No USDA API or files anywhere. Sources: menu-declared kcal (FSSAI chains), **INDB** recipes, LLM estimate. ⚠️ INDB itself filled some ingredient gaps with UK/US tables — see §5.4 for the decision you need to make. |
| G8 | Feedback "after 2 hrs" has no mechanism | `reminders` table + backend scheduler (60 s tick) + **Web Push** with **in-app inbox fallback**. Auto-cancel if the user logs first. Expiry, quiet hours, max 1 follow-up per session. **No intake is ever assumed if the user doesn't answer.** **[MVP: in-app + push if time]** |
| G9 | Voice and UI could diverge | One **service layer** shared by UI and voice. Every service returns a **Response Envelope** (`speech_text` + `cards[]` + `actions[]`). UI pages and the voice overlay render the **same card components**. **[MVP]** |
| G10 | Voice can't upload images | The voice router returns an `open_camera` action. The capture is linked to the voice session, and the result is spoken + shown as a card. **[MVP]** |
| G11 | Home flow intent unclear | Two intents: **craving** ("I want rajma chawal") and **suggest** ("what should I cook, I have paneer and spinach"). Both use the same ranking engine. **[MVP: craving; suggest with ingredients = MVP-lite]** |
| G12 | Meal slot and daily budget unknown | Meal slot inferred from local time + habit timing. Per-meal budget = remaining daily target × slot share (habit-learned, default split). **[MVP]** |
| G13 | Day boundaries | Per-user timezone (default `Asia/Kolkata`). "Today" = the user's local calendar day. **[MVP]** |
| G14 | Health safety | 18+ gate. Targets never below estimated BMR. No "skip the meal" advice. Diabetes-aware goal shows a "not medical advice" note. Allergens are **hard filters**. **[MVP]** |
| G15 | Privacy | Explicit consent for storing meal history and for voice audio (audio is not stored by default). "Delete my data" endpoint. Health data is treated as sensitive. **[MVP: consent + delete]** |
| G16 | Cost and credits | Cache OCR by image SHA-256, cache matching by normalized name, one Prism call per menu (batched questions), provider call log. **[MVP]** |

---

## 1. High-level architecture

```mermaid
flowchart LR
  subgraph Client[React + Vite PWA]
    UI[Pages: Menu Scan, Home Meal, Today, Habits]
    VO[Voice Overlay]
    CARDS[Shared Card Components]
    SW[Service Worker: push + offline shell]
  end
  subgraph API[FastAPI backend]
    R[Routes]
    VOICE[Voice Orchestrator + Intent Router]
    MS[Menu Scan Pipeline]
    REC[Recommendation Engine]
    HOME[Home Meal Service]
    INT[Intake Service]
    HAB[Habit Services: Events, Profile, Context, Insights]
    REM[Reminder Planner + Dispatcher]
    KB[Knowledge Base: Matcher + Nutrition]
    JOBS[Job Runner + Scheduler]
  end
  subgraph SB[Supabase]
    AUTH[Auth]
    PG[(Postgres + pg_trgm)]
    ST[(Storage: menu-images)]
    RT[Realtime]
  end
  subgraph SV[Sarvam AI]
    STT[Saaras v4]
    TTS[Bulbul v4]
    LLM[Sarvam 105B]
    PR[Prism]
    TR[Mayura / Sarvam-Translate]
    DOC[Document AI / Vision]
  end
  UI --> CARDS
  VO --> CARDS
  Client -- JWT --> R
  Client --> AUTH
  Client -- upload --> ST
  RT -- scan progress --> Client
  R --> VOICE & MS & HOME & INT & HAB
  VOICE --> MS & HOME & INT
  MS --> KB --> REC
  HOME --> KB
  HOME --> REC
  REC --> HAB
  INT --> HAB
  REM --> HAB
  JOBS --> MS & REM & HAB
  API --> PG
  MS --> DOC
  KB --> TR & PR & LLM
  REC --> PR & LLM
  VOICE --> STT & TTS & PR & LLM
  REM -- Web Push --> SW
```

### 1.1 Layering rules
1. **Routes** only validate input, resolve the user, and call one service.
2. **Services** contain product logic. They never import `sarvamai` directly.
3. **Providers** are thin wrappers around Sarvam, Supabase Storage and Web Push (already built in the backend zip).
4. **Repositories** (`app/db/`) are the only place SQL lives.
5. Every flow reads the user's state through **one call**: `ContextBuilder.build(user_id)`.

### 1.2 Hackathon deployment
- Frontend: static build on any static host, served over HTTPS (needed for mic, camera and push).
- Backend: **one** container/instance (the scheduler and in-process job runner assume a single instance — documented constraint).
- Supabase: one project. Backend uses the **service role key** (server-side only). Frontend uses the **anon key** only for Auth, Storage upload and Realtime subscription.

---

## 2. Habit layer (the "agent" that powers everything)

```mermaid
flowchart TB
  subgraph Writes
    E1[meal logged] --> EV
    E2[reco shown / chosen] --> EV
    E3[reminder answered / ignored] --> EV
    E4[goal changed] --> EV
    EV[(habit_events)]
  end
  EV --> PB[Profile Builder: deterministic]
  ML[(meal_logs + items)] --> PB
  PB --> HP[(habit_profiles.stats)]
  HP --> CB[Context Builder]
  G[(goals)] --> CB
  P[(profiles)] --> CB
  ML --> CB
  CB --> UC{{UserContext}}
  UC --> MenuReco & HomeReco & Reminders & Voice
  HP --> IG[Insight Generator: LLM weekly] --> HI[(habit_insights)]
```

### 2.1 Components
| Component | Responsibility | Trigger | LLM? |
|---|---|---|---|
| **Habit Event Log** | Append-only record of behaviour (`habit_events`) | Every relevant action | No |
| **Profile Builder** | Recomputes `habit_profiles.stats` (§2.2) | After every meal log write (debounced 30 s) + nightly 03:00 local | No |
| **Context Builder** | Builds `UserContext` (§2.3) for a request | Every recommendation, voice turn, reminder plan | No |
| **Insight Generator** | 2–3 plain-language insights per week in the user's language | Weekly + on demand | Yes (105B) |

### 2.2 `habit_profiles.stats` (JSON, versioned)
```json
{
  "version": 1,
  "window_days": 28,
  "days_logged": 17,
  "avg_daily": {"kcal": 1890, "protein_g": 58, "carbs_g": 240, "fat_g": 68, "fiber_g": 19},
  "adherence_rate_7d": 0.57,            // days within ±10% of kcal target / days logged
  "streak_days": 4,                     // consecutive days with ≥1 log
  "slot_share": {"breakfast": 0.22, "lunch": 0.36, "snack": 0.12, "dinner": 0.30},
  "slot_time_median": {"breakfast": "08:40", "lunch": "13:30", "snack": "17:15", "dinner": "21:10"},
  "eat_out_per_week": 2.5,
  "weekday_overshoot": {"fri": 1.24, "sat": 1.18},   // avg kcal / target
  "top_foods": [{"food_id": "...", "name": "Paneer tikka", "count": 5}],
  "top_cuisines": ["north_indian", "south_indian"],
  "fried_share_7d": 0.33,
  "protein_gap_avg_g": 12,
  "reco_acceptance": {"shown": 14, "chosen": 9, "chosen_bucket": {"best": 5, "better": 3, "good": 1}},
  "followup_response_rate": 0.64,
  "portion_ratio_avg": 0.9,             // eaten portion vs recommended
  "explicit_dislikes": ["karela"],
  "cold_start": false                   // true if days_logged < 3 → use defaults
}
```

### 2.3 `UserContext` (the single input to every flow)
```json
{
  "user_id": "uuid",
  "now_local": "2026-12-27T20:05:00+05:30",
  "language_code": "hi-IN",
  "profile": {"diet": "veg", "allergies": ["peanut"], "dislikes": ["karela"]},
  "goal": {"type": "weight_loss", "targets": {"kcal": 1800, "protein_g": 90, "carbs_g": 200, "fat_g": 55, "fiber_g": 30}},
  "today": {"kcal": 1050, "protein_g": 41, "meals_logged": 2},
  "remaining": {"kcal": 750, "protein_g": 49},
  "meal_slot": "dinner",
  "meal_budget": {"kcal": 680, "protein_g": 35},
  "habits": {"cold_start": false, "weekday_overshoot_today": 1.24, "fried_share_7d": 0.33,
             "top_cuisines": ["north_indian"], "liked_food_ids": ["..."], "protein_gap_avg_g": 12}
}
```
**Meal budget rule:** `meal_budget.kcal = remaining.kcal × slot_share[slot] / Σ slot_share[slots not yet eaten today]`, clamped to `[0.15, 0.6] × target.kcal`. Cold start uses the default split 25/35/10/30.

### 2.4 Goal targets (onboarding)
- BMR via Mifflin–St Jeor (needs sex, age, height, weight) × activity factor = maintenance.
- `weight_loss`: maintenance − 15% (never below BMR). `muscle_gain`: +10%. `maintain` / `diabetes_aware`: maintenance.
- Protein: 1.0 g/kg (loss, maintain) or 1.6 g/kg (gain). Fat 25–30% of kcal, carbs = rest, fibre 30 g.
- Users can edit any target. Values are stored on the goal row so history stays correct when goals change.
- Cite the ICMR-NIN 2024 guidelines in-app as reading material; do not embed their tables (licence).

---

## 3. Flow 1 — Menu scan recommendation

### 3.1 End-to-end sequence
```mermaid
sequenceDiagram
  actor U as User
  participant FE as PWA
  participant ST as Supabase Storage
  participant API as FastAPI
  participant JR as Job Runner
  participant DOC as Sarvam Doc AI
  participant KB as Knowledge Base
  participant REC as Reco Engine
  participant RT as Realtime
  U->>FE: capture/upload 1..N images (or voice: "scan the menu")
  FE->>API: POST /menu-scans {channel, voice_session_id?, restaurant_name?}
  API-->>FE: {scan_id, upload_paths[]}
  FE->>ST: upload images to menu-images/{user}/{scan}/{n}.jpg
  FE->>API: POST /menu-scans/{id}/start {images[{path, sha256, language_hint}]}
  API->>JR: enqueue scan
  API-->>FE: 202 {status: queued}
  FE->>RT: subscribe menu_scans:id
  JR->>DOC: parse each image in parallel (cache by sha256)
  JR->>JR: LLM structures each page → items
  JR->>JR: de-duplicate across pages
  JR->>KB: match each item → food + nutrition + tier
  JR->>REC: rank(items, UserContext) → buckets
  JR->>API: create recommendation_session + items, reminder(+2h)
  RT-->>FE: status=completed, session_id
  FE->>API: GET /recommendations/{session_id}
  API-->>FE: Response Envelope (cards + speech_text)
  FE->>U: Best / Better / Good (voice: speak + overlay card)
```

### 3.2 Scan state machine
`created → uploading → queued → ocr_running → structuring → matching → ranking → completed`
Side exits: `partially_completed` (≥1 page failed but ≥1 item ranked), `failed` (no items), `cancelled`.
Each transition updates `menu_scans.status` + `progress` (0–100) so Realtime pushes it to the UI.

### 3.3 Stage details
| Stage | Detail | Failure handling |
|---|---|---|
| Upload | Max 6 images, ≤ 8 MB each, JPEG/PNG/HEIC→JPEG client-side resize to 2000 px long edge | Reject early with a clear message |
| OCR | Document AI `parse`, `language` = user hint or user language (`or-IN` for Odia on Doc AI). Parallel, max 3 concurrent. Cache `ocr_text` by `sha256` | Page → `ocr_status=failed`; scan continues |
| Structuring | 105B → JSON items per page: `name_raw, name_en, description, price, section, declared_kcal, declared_serving, veg_marker, cooking_method_hint` | Retry once with a stricter prompt; then skip the page |
| De-dupe | Key = normalized `name_en` + price. Keep the richest record | — |
| Declared kcal | If the menu prints kcal (FSSAI chains), use it → **tier `declared`** | Ignore implausible values (<20 or >3000 kcal) |
| Matching | §5.2 ladder | Unmatched → tier `estimated` |
| Ranking | §6 | If Prism fails → deterministic score only, flagged |

### 3.4 Voice-triggered variant
1. User: "Menu scan karo" → intent `menu_scan` → envelope `actions:[{type:"open_camera", scan_id}]`, speech "Show me the menu pages, then tap done."
2. Capture happens inside the voice overlay (same uploader component).
3. On completion the voice session receives the result: speech = top pick + one reason + "two more options on screen", plus `RecommendationCard` (compact mode) in the overlay.

### 3.5 Feedback loop (shared by flows 1 and 2) — see §8.

---

## 4. Flow 2 — Home meal recommendation

### 4.1 Intents (detected by the voice router or chosen in the UI)
| Intent | Example | Candidate set |
|---|---|---|
| `craving` | "Aaj rajma chawal khana hai" | The matched dish **+ variants** (healthier preparation, portion change) **+ similar dishes** (same category/cuisine) |
| `suggest` | "What should I cook? I have paneer and spinach" | Foods whose ingredient list overlaps the stated ingredients (≥50% of main ingredients), else category filter by meal slot |
| `plan_day` [LATER] | "Plan my meals today" | Combination search across slots |

### 4.2 Sequence
```mermaid
sequenceDiagram
  actor U as User
  participant FE as PWA
  participant API as FastAPI
  participant KB as Knowledge Base
  participant REC as Reco Engine
  U->>FE: text/voice "I want rajma chawal" (+ optional ingredients)
  FE->>API: POST /home-recommendations {intent?, text, ingredients[]}
  API->>API: parse request (105B JSON) → {intent, dishes[], ingredients[], constraints}
  API->>KB: resolve dishes + candidate generation
  API->>REC: rank(candidates, UserContext, mode="home")
  REC-->>API: buckets + adjustments (portion, swaps, add-ons)
  API->>API: create session + reminder at slot_time_median + 60 min
  API-->>FE: Response Envelope
```

### 4.3 Home-specific outputs per item
- **Portion** in household measures: "1 katori rajma (150 g) + ¾ cup rice".
- **Adjustments** (max 2): "use 1 tsp oil instead of 2", "swap half the rice for salad".
- **Add-on to close a gap**: "add 1 bowl curd (+protein)" if `meal_budget.protein_g` is not met.
- Nutrition shown **after** adjustments, with the tier label.
- Adjustments are generated by 105B from a fixed list of allowed modifications (§6.4) so the numbers stay computable.

---

## 5. Knowledge base (dataset + matching)

### 5.1 Sources and tiers
| Tier | Source | Confidence | Shown as |
|---|---|---|---|
| `declared` | kcal printed on the menu | high (±25% legal tolerance) | "Declared by restaurant" |
| `indb` | INDB recipe matched from its normalized name/aliases | medium-high | "INDB reference" |
| `demo` | BiteMe's small seed dataset (not INDB) | illustrative | "Demo value" |
| `estimated` | 105B estimate from name + description + cooking method | low | "Rough estimate" |
| `user` | User-entered values | as entered | "Your entry" |

### 5.2 Matching (current implementation)
1. Normalize the name to lowercase Latin text and remove punctuation/noise.
2. `FoodsRepo.search` queries `foods.name_norm` with `pg_trgm` and checks the `foods.aliases text[]` GIN index.
3. `best_match` reranks up to 8 rows using RapidFuzz token-set similarity and accepts a score ≥ 0.58.
4. Otherwise, if Sarvam is configured, estimate one typical serving with 105B. Estimates are labelled; they are not persisted as reference foods.
5. Meal suggestions by ingredients search the normalized `food_ingredients.ingredient_norm` imported from INDB's `recipes.xlsx`.

### 5.3 Ingestion pipeline (one-off scripts) [MVP]
The source of truth is the public repository [lindsayjaacks/Indian-Nutrient-Databank-INDB-](https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-).
Its checked-in workbooks include `INDB.xlsx` (1,014 recipes), `recipes.xlsx`, `recipes_names.xlsx`,
`recipes_servingsize.xlsx`, and `recipe_links.xlsx`. `scripts/ingest_indb.py` imports recipe codes and
`primarysource`, exact per-serving macros, all workbook nutrients as JSON, common-name aliases, source links,
and ingredient names/amounts/units into `foods` and `food_ingredients`. Categories are inferred from recipe names
because the source workbook has no category or state field. Re-running updates each recipe and replaces its ingredient
rows transactionally. `scripts/generate_aliases.py` appends romanized aliases to `foods.aliases`.

### 5.4 ⚠️ Decision needed: INDB and the "no USDA" rule
The INDB paper says ingredient gaps were filled from UK and US food composition tables. Options:
- **A (recommended for the hackathon):** use INDB as published, credit all upstream sources, and add a footnote. We still call no USDA API and ship no USDA files.
- **B (strict):** exclude recipes whose `recipes.xlsx.food_code` contains the `US` prefix used by the repository for USDA ingredient codes. The importer preserves that code on each `food_ingredients` row; this would produce a smaller dataset.
Also email Anuvaad to confirm product use (no explicit data licence found).

---

## 6. Recommendation engine (shared by flows 1 and 2)

### 6.1 Pipeline
`candidates → hard filters → features → Prism batch → score → buckets → explanations → envelope`

### 6.2 Hard filters (→ bucket `excluded`, shown collapsed with a reason)
- Diet mismatch (veg user, non-veg dish; Jain: onion/garlic/root vegetables in ingredients).
- Allergen present in known or likely ingredients.
- Explicit dislike.
- Single item > 1.5 × daily remaining kcal **and** goal = weight_loss.

### 6.3 Score (0–1), weights in config
| Feature | How | Weight |
|---|---|---|
| `goal_fit` | Prism `noul`: "Does this dish fit the user's goal for this meal?" (state = UserContext + dish) | 0.40 |
| `budget_fit` | 1 if kcal_high ≤ meal_budget; linear to 0 at 1.5 × budget | 0.20 |
| `gap_fit` | min(protein_g / meal_budget.protein_g, 1) for protein goals; fibre for diabetes_aware | 0.15 |
| `habit_affinity` | +liked foods/cuisines, −pattern penalties (e.g. fried_share_7d > 0.3 and dish is fried; weekday overshoot day and dish is heavy). Neutral 0.5 at cold start | 0.15 |
| `confidence` | declared 1.0, reference 0.85, estimated 0.6 | 0.10 |

**One Prism call per session**: all dishes' `goal_fit` questions plus one `best_pick` choice in a single request.

### 6.4 Buckets
- **Best**: top ≤ 3 with score ≥ 0.70.
- **Better**: next ≤ 5 with score ≥ 0.55.
- **Good**: next ≤ 7 with score ≥ 0.40.
- **Others**: the rest (collapsed). **Excluded**: hard-filtered (collapsed, with reason).
- Fallback: if no item reaches 0.70, the top item becomes Best with the flag `relative_best=true` and the UI says "best available here".
- Allowed modifications for suggestions: less oil/butter/ghee, grilled instead of fried, gravy on the side, half portion, roti instead of naan, add salad/curd/dal.

### 6.5 Explanations
105B writes **one sentence per Best/Better item** from the score breakdown (never invents numbers; numbers are injected by the template). Example: "High protein and fits your 680 kcal dinner budget."

---

## 7. Flow 3 — Today's intake

### 7.1 Responsibilities
1. **View**: progress vs active goal (kcal ring + protein/carbs/fat/fibre bars), meals by slot, remaining budget, streak.
2. **Log**: manual or voice entry ("2 roti and dal for lunch") → parsed → matched via §5.2 → confirm screen → saved.
3. **Follow-up landing**: `/today?log=<reminder_id>` opens **log mode** pre-filled with the session's recommended items + "something else" + "didn't eat".
4. **Edit/delete** a logged meal (recomputes totals and habit profile).

### 7.2 Data
- Totals come from the `daily_intake` view (user's local day).
- Every write → `habit_events(meal_logged)` → debounced profile rebuild.
- Visual hook: a "remaining for dinner" chip computed from `UserContext.meal_budget`.

---

## 8. Reminders and feedback loop

### 8.1 State machine
`scheduled → sent → answered` · `scheduled|sent → cancelled` (user logged first) · `sent → expired` (24 h, no answer)

### 8.2 Rules
| Rule | Value |
|---|---|
| Restaurant follow-up | `due_at = session.created_at + 2 h` |
| Home follow-up | `due_at = today's slot_time_median + 60 min` (default: session + 2 h) |
| Quiet hours | 22:30–08:00 local → shift to 08:30 |
| Max per session | 1 follow-up, 1 in-app reminder card |
| Auto-cancel | Any meal log linked to the session, or a log in the same slot after the session |
| No answer | Mark `expired`; record `habit_events(followup_ignored)`; **never impute intake** |
| Daily log nudge [LATER] | At a learned slot time if nothing is logged for that slot |

### 8.3 Dispatch
- Scheduler tick every 60 s: `SELECT ... WHERE status='scheduled' AND due_at <= now() FOR UPDATE SKIP LOCKED`.
- Channel 1: **Web Push** (VAPID keys, `pywebpush`) if the user has a subscription. Payload = title, body in the user's language, `url=/today?log=<id>`. Note: iOS delivers web push only to PWAs added to the home screen.
- Channel 2: **In-app inbox** (always): pending reminders shown as a banner card on next app open.

### 8.4 Answer handling
`POST /reminders/{id}/answer {choice: "item"|"other"|"skipped", items[{recommendation_item_id|food_id|text, portion}]}` → creates `meal_logs` (source `followup`) → events `reco_chosen` (with bucket) / `followup_answered` → profile rebuild.

---

## 9. Voice architecture

### 9.1 Turn pipeline
```mermaid
flowchart LR
  A[audio webm ≤25 s] --> B[Saaras v4 transcribe + keyterms]
  B --> C[Intent router: Prism choice]
  C -->|menu_scan| D[open_camera action]
  C -->|home_meal| E[Home Meal Service]
  C -->|log_meal| F[Intake Service: parse + confirm]
  C -->|intake_query| G[Intake Service: summary]
  C -->|clarify / waiter| H[Waiter Service]
  C -->|smalltalk / other| I[105B short reply]
  D & E & F & G & H & I --> J[Response Envelope]
  J --> K[Bulbul v4 speech in user language]
  J --> L[Cards in voice overlay]
```

### 9.2 Intent router
Prism `choice` with options: `menu_scan, home_meal, log_meal, intake_query, waiter, goal_change, other`. If top p < 0.55 → ask one clarifying question. Slots (dish names, portion, slot) are extracted by 105B JSON only after routing.

### 9.3 Response Envelope (one contract for UI and voice)
```json
{
  "envelope_version": 1,
  "speech_text": "Best pick: tandoori paneer tikka with one roti, about 450 to 550 calories.",
  "language_code": "hi-IN",
  "audio_b64": null,
  "cards": [{"type": "recommendation", "data": {...}}],
  "actions": [{"type": "open_camera", "scan_id": "..."}],
  "expects_reply": true,
  "session": {"voice_session_id": "...", "state": "RECOMMEND"}
}
```
Card types: `recommendation`, `home_meal`, `intake_summary`, `meal_logged`, `log_confirm`, `clarify`, `waiter`, `error`. Each card has a `mode: "full" | "compact"` render; voice uses compact.

### 9.4 Speech rules
≤ 2 sentences, ranges not exact numbers, ends with one next step, spoken in the detected language (fallback: profile language; Bulbul's 11 languages; ml/od via bulbul:v3).

---

## 10. Low-level design: backend

### 10.1 Package layout
```
app/
  core/        config.py  auth.py  errors.py  logging.py
  db/          pool.py  schema.py  repos/{users,foods,menus,recos,meals,habits,reminders}.py
  providers/   sarvam.py  storage.py  push.py
  domain/      models.py (profile, goal, nutrition, candidate, meal, envelope)
  services/
    menu/          pipeline.py
    nutrition/     matcher.py  text.py
    recommendation/ engine.py  home.py  service.py
    intake/        service.py  parser.py
    habit/         profile_builder.py  context.py  targets.py
    reminders/     planner.py  dispatcher.py
    voice/         orchestrator.py
  workers/     scheduler.py (reminder loop; menu jobs run in-process)
  api/routes/  profile.py menu.py recos.py intake.py reminders.py voice.py push.py habits.py internal.py
scripts/       ingest_indb.py  seed_demo_foods.py  generate_aliases.py  smoke_test.py
supabase/migrations/001_core.sql ... 004_schema_alignment.sql
```
DB access: **psycopg 3 with a connection pool** to Supabase Postgres. Startup validates required repository tables and columns before serving requests. Profile, meal, recommendation and reminder writes use transactions; menu-image uploads use the backend service-role key.

### 10.2 API contract
Implementation correction: the active error envelope is `{"error":{"code","message"}}`; the route table below
lists the running v2 API rather than the planned routes in the original design.
All routes: `Authorization: Bearer <supabase access token>`. Errors: `{error, code, retryable}`.

| Method | Path | Request | Response |
|---|---|---|---|
| GET | `/api/me` | — | Profile + active goal + public push key |
| PUT | `/api/me/profile` | `ProfileIn` | Updated profile + active goal |
| POST | `/api/menu-scans` | Multipart images or menu text, restaurant, slot | 202 `{scan_id,status}` |
| GET | `/api/menu-scans/{scan_id}` | — | Scan status + envelope when done |
| POST | `/api/home-recommendations` | `{text?,dishes?,ingredients?,slot?,quick?}` | Envelope |
| GET | `/api/recommendations/{session_id}` | — | Stored envelope |
| GET | `/api/intake/today` | — | Totals, meals, habits and follow-ups |
| POST | `/api/intake/parse` | `{text}` | Parsed items + optional slot |
| POST | `/api/meals` | `MealLogIn` | 201 meal id + refreshed Today |
| GET | `/api/meals?days=7` | — | Meals and nested items |
| DELETE | `/api/meals/{meal_id}` | — | `{ok:true}` |
| GET | `/api/reminders/{id}` | — | Follow-up detail + recommendation choices |
| POST | `/api/reminders/{id}/answer` | Slot + logged items | Meal id + refreshed Today |
| POST | `/api/reminders/{id}/dismiss` | `{skipped_meal}` | `{ok:true}` |
| GET/POST | `/api/habits`, `/api/habits/rebuild` | — | Statistics + insights |
| GET | `/api/push/public-key` | — | Public VAPID key |
| POST | `/api/push/subscribe`, `/unsubscribe`, `/test` | Subscription / endpoint | Push result |
| POST | `/api/voice/turn` | Multipart audio + language | Transcript, reply, card, optional audio |
| POST | `/api/voice/text` | `{text}` | Typed intent/reply/card |
| POST | `/internal/dispatch` | `x-cron-secret` header | Reminder dispatch counts |

### 10.3 Key pydantic models (abridged)
```python
class Nutrition(BaseModel):
    kcal: float = 0; protein_g: float = 0; carbs_g: float = 0; fat_g: float = 0
    fibre_g: float = 0; sugar_g: float = 0; sodium_mg: float = 0; sfa_g: float = 0

class Candidate(BaseModel):
    ref: str; name: str; food_id: int | None; nutrition: Nutrition
    provenance: Literal["declared", "indb", "demo", "estimate", "user"]

class Envelope(BaseModel):
    kind: Literal["restaurant", "home"]; session_id: str | None
    tiers: dict[str, list[RecoItem]]; excluded: list[dict]
    context: dict; followup: dict | None
```

### 10.4 Jobs
- Menu scans run as in-process `asyncio` tasks; scan state is persisted in `menu_scans`, but a process restart requires the user to retry the scan.
- `scheduler.py` runs the DB-backed reminder dispatcher every `SCHEDULER_INTERVAL_SEC` (default 30 seconds).
- Run one API instance with the scheduler enabled, or disable it and call `/internal/dispatch` from a trusted cron.

### 10.5 Caching and cost controls
There is currently no persistent OCR, dish-match, or estimated-nutrition cache. `foods.aliases` stores names from
`recipes_names.xlsx` and optional generated aliases; `food_ingredients` is indexed for home-meal searches. Add a
cache table only when an implementation actually reads and writes it.

---

## 11. Low-level design: frontend (React + Vite + TS)

```
src/
  App.tsx         page routing + app shell
  main.tsx        Supabase session bootstrap + providers
  lib/            api.ts (typed fetch + JWT)  supabase.ts  audio.ts  image.ts  push.ts  types.ts
  features/
    home/HomePage.tsx  cook/CookPage.tsx  scan/ScanPage.tsx
    today/TodayPage.tsx  today/LogSheet.tsx  today/FollowupSheet.tsx
    me/MePage.tsx  onboarding/Onboarding.tsx  voice/VoiceOverlay.tsx
  components/Envelope.tsx (shared full/compact recommendation renderer)
```
- State/data: TanStack Query for server state; `src/lib/types.ts` mirrors the active Pydantic models.
- Routes: `/` home, `/scan`, `/cook`, `/today` (`?log=<reminder_id>`), `/me`; voice overlay is available on every page.
- Real Supabase mode requires both the project URL and anonymous/publishable public key. The app shows sign-in
  configuration errors before making authenticated API requests.

---

## 12. Security, privacy and safety
- Service role key only on the backend. RLS on every user table (defence in depth for any direct client reads).
- The frontend requires both the Supabase project URL and anonymous/publishable public key; anonymous sign-in must
  be disabled and Google, GitHub, or Email authentication configured in Supabase Authentication. It does not render
  authenticated app routes without a user session.
- The backend verifies the configured project's JWT signature, issuer, audience, authenticated role, and UUID subject.
- Storage bucket `menu-images` private; path prefix `{user_id}/`; signed URLs; images deleted after 30 days.
- Voice audio is not stored. Transcripts are stored only in `voice_sessions.history` (last 10 turns) with consent.
- `DELETE /me` purges all user rows and storage objects.
- Safety: 18+ gate, BMR floor, allergens as hard filters, "not medical advice" note for the diabetes-aware goal, no streak-shaming copy.

---

## 13. Hackathon build order (maps to the remaining days)
| Day | Backend | Frontend |
|---|---|---|
| 26 | Migration, auth, INDB ingest, alias generation, matcher | Onboarding, Supabase auth, API client, Today page (read) |
| 27 | Menu scan pipeline, recommendation engine, envelope | Scan page (multi-upload + progress), RecommendationCard |
| 28 | Home meal, intake parse/log, reminders (in-app), habit profile/context | Home meal page, log mode, voice overlay + EnvelopeRenderer |
| 29 | Push (if time), hardening, smoke tests, README + data credits | Polish, demo recording, submission |

## 14. Open items
1. INDB licence confirmation + the §5.4 USDA decision.
2. Bulbul v4 voice IDs per language.
3. Doc AI result shape (verify with a real menu).
4. Sarvam credits per call (smoke test).
