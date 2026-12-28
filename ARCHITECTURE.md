# BiteMe.ai architecture

BiteMe.ai is a goal-aware food companion. The **Living Sage** interface helps users decide what to eat, confirm what they actually ate, and see how their confirmed meals shape future recommendations. This document describes the current implementation; use the [README](README.md) for setup and the [Living Sage design system](docs/design-system.md) for visual and interaction conventions.

## 0. Product invariants

- **A pick is not a meal log.** Previewing or choosing a dish does not change intake or grow the garden. Only a confirmed meal does. Skipping, dismissing, or ignoring a follow-up does not impute intake.
- **Nutrition keeps its source.** INDB references, restaurant-declared calories, demo values, AI estimates, and user-entered values stay distinguishable through ranking and logging.
- **Dates have different jobs.** `local_date` determines which day owns a meal; `eaten_at` represents the meal time. Current recommendations use today's intake and the latest habit profile, not whichever date the user is browsing.
- **G14 - Nutrition safety:** Supplied birth years must meet the 18+ check. Generated and manually adjusted energy targets have an estimated BMR and minimum calorie floor. Diet, avoided foods, and known or likely allergen matches can exclude a dish; a match or estimate is not an allergen-safety guarantee.

## 1. Runtime overview

```mermaid
flowchart LR
  PWA["React / Vite PWA"] -->|Restore or create anonymous session| Auth["Supabase Auth"]
  PWA -->|Bearer token and food requests| API["FastAPI"]
  API --> Services["Menu, recommendation, intake, habits, voice"]
  API --> DB[("Supabase Postgres")]
  Services --> DB
  Services --> Sarvam["Sarvam chat, Document AI, STT, translation, TTS"]
  API -->|Optional background-scan image storage| Storage["Private menu-images bucket"]
  DB --> Scheduler["Reminder dispatcher"]
  Scheduler -->|Web Push| PWA
```

### 1.1 Layering rules

- [FastAPI routes](backend/app/api/routes/) validate requests, resolve the authenticated user and wire together services. [Pydantic models](backend/app/domain/models.py) define shared payloads.
- [Services](backend/app/services/) implement product rules. [Repositories](backend/app/db/repos/) own runtime SQL via pooled **psycopg 3** connections; [providers](backend/app/providers/) isolate Sarvam, Supabase Storage, and Web Push calls.
- [`build_context`](backend/app/services/habit/context.py) assembles the current goal, targets, intake, meal slot and budget, food preferences, language, and active habit nudges. Both recommendation flows use it. Explicit slot overrides are supported by the home and background-scan APIs; otherwise the slot comes from the profile's meal times or default time boundaries. The kcal budget uses fixed slot shares, remaining daily energy, a cap based on the planned share, and a 150 kcal floor.

### 1.2 Deployment

Serve the frontend over HTTPS for camera, microphone, and push. The web client uses `VITE_API_BASE` (or `VITE_API_URL`) or same-origin `/api`; local Vite development proxies `/api` to the backend. The backend applies `CORS_ORIGINS` when the origins differ. Keep the current single-process assumptions in mind: background scans and the Home estimate-preview cache are process-local. Reminder state is in Postgres and can be dispatched by the in-process scheduler or a trusted cron.

## 2. Habit Garden

[Habit Garden](frontend/src/features/habits/HabitsPage.tsx) shows growth based on distinct logged days, **Your Food DNA** patterns with meal evidence, a **This week** summary, and a **Food timeline**. Timeline entries link to the corresponding date in Daily nutrition, and users can open the same manual log sheet directly from the garden.

- [`rebuild_habit_profile`](backend/app/services/habit/context.py) reads non-deleted meals from **2000-01-01 through today** in the profile timezone and reads the last **28 days** of behavior events. The [builder](backend/app/services/habit/profile_builder.py) is deterministic. It persists stats and evidence-bearing insights in `habit_profiles`; events supplement meal evidence rather than replacing it.
- Garden growth and confidence use distinct logged days across the rebuild range (`cold`: fewer than 3, `warming`: 3-6, `established`: 7+). Recent counters are separate. The seven-calendar-day window includes today for logged-day counts but excludes today from completed-day nutrition averages. A streak ends today, or yesterday if today has no log.
- For Food DNA's completed-day nutrition patterns, the builder uses recent completed logged days if there are at least three, and can fall back to older completed logged days when there is too little recent evidence. Individual patterns have their own rules and supporting meal IDs. The timeline requests up to **3,650 days**, separately from single-day navigation and the habit rebuild range.
- Meal creation (including backdated entries) and soft deletion rebuild the profile inline. Dismissing a follow-up and explicitly requesting a rebuild also recompute it; there is no nightly LLM insight job. Feedback is stored separately in `habit_profiles.feedback`, so it survives a rebuild. A rejected pattern remains visible in Habit Garden but does not nudge ranking. Active nudges require at least three logged days.

## 3. Eat Out

### 3.1 Living Sage journey

[`ScanPage`](frontend/src/features/scan/ScanPage.tsx) (`/scan`) supports camera capture, gallery upload, and typed dishes. Users can reorder or remove up to five photos, then review and correct extracted dishes before submitting them for ranking. The review endpoint limits each photo to 8 MB.

```mermaid
sequenceDiagram
  actor U as User
  participant PWA as Eat Out
  participant API as FastAPI
  participant DocAI as Sarvam Document AI
  U->>PWA: Capture or upload pages, or type dishes
  PWA->>API: POST /api/menu-review
  opt Photos provided
    API->>DocAI: Read menu text
    DocAI-->>API: Extracted text
  end
  API-->>PWA: Structured dishes and match flags
  U->>PWA: Correct, remove, and confirm dishes
  PWA->>API: POST /api/verified-menu
  API-->>PWA: Ranked recommendation Envelope
```

The recommendation view supports dish comparison and portion details. When a reference exists, it can show ingredients for the **matched recipe**, not a verified list of what the restaurant used. The Voice Lounge's `open_scan` action navigates to this same screen.

### 3.2 Background scan API

The current Eat Out page does not use this alternative path. `POST /api/menu-scans` accepts photos or menu text as multipart form data and returns `202` with a scan ID. The request handler can store the photos in the private `menu-images` bucket before starting an in-process task. That task reads the pages, structures the menu, writes `menu_items`, and links the resulting recommendation session to the scan.

Poll `GET /api/menu-scans/{scan_id}` for `queued -> reading -> matching -> ranking -> done` (with `failed` as an error exit). The result includes the envelope when done. There is no Realtime subscription, per-image table, or durable queue. If the API restarts mid-scan, retry with a new scan.

### 3.3 Menu interpretation

[The menu pipeline](backend/app/services/menu/pipeline.py) combines OCR text and typed text and extracts dish names, prices, sections, descriptions, and declared calories. It discards declared kcal outside 20-3,000. Where a reference or estimate supplies a base nutrient profile, valid restaurant-declared kcal takes precedence and the pipeline scales that profile to it. This does **not** make the other nutrients restaurant-declared measurements. There is no persistent OCR cache.

## 4. Home and Cook at home

- **Home** (`/`, [`HomePage`](frontend/src/features/home/HomePage.tsx)) starts with **What should I eat next?**. `GET /api/home-preview` ranks options for the current slot without creating a recommendation session, meal, or reminder in Postgres. `POST /api/home-choice` rechecks the selected food against current preferences, creates a recommendation session, and records the choice on its follow-up; it does not log the meal. Off-catalog picks use a user-bound, in-process `preview_id` valid for up to 15 minutes. A missing, expired, or evicted preview requires refreshing the picks; the server does not trust client-supplied nutrition for a choice.
- **Cook at home** (`/cook`, [`CookPage`](frontend/src/features/cook/CookPage.tsx)) submits a craving, pantry ingredients, or a request for ideas to `POST /api/home-recommendations`. [`meal_options`](backend/app/services/recommendation/home.py) combines exact or fuzzy references, similar foods, and ingredient search with suggestions from Sarvam when configured. The prompt considers the request, pantry, goal, remaining budget, diet, allergies, avoided foods, preferred cuisines, region, and habits. Off-catalog suggestions can get labelled estimates. Catalog matching and discovery can run without Sarvam. Suggested preparation or portion tweaks are advice, not a recalculation of the displayed recipe.

## 5. Nutrition reference and matching

### 5.1 Provenance

| API value | Meaning |
|---|---|
| `declared` | Kcal printed on the restaurant menu; other nutrients may come from a scaled reference or estimate. |
| `indb` | Matched recipe from the Indian Nutrient Databank. |
| `demo` | Seeded sample value, separate from INDB. |
| `estimate` | AI estimate for a typical serving (marked approximate). |
| `user` | Nutrition entered by the user. |

### 5.2 Matching and portions

[`FoodsRepo.search`](backend/app/db/repos/foods.py) uses Postgres `pg_trgm` on normalized dish names and an indexed exact alias check. [`best_match`](backend/app/services/nutrition/matcher.py) reranks up to eight rows by RapidFuzz token-sort similarity against names and aliases and accepts scores of at least **0.84**. Pantry search also checks `food_ingredients.ingredient_norm`. Unmatched foods can go through a batched Sarvam estimate; estimates are not written into the reference catalog.

A default portion uses published per-serving values when available. Explicit gram quantities scale the per-100 g values, falling back to the serving values if needed. Confirmed meal items store the nutrition for the quantity logged, rather than recalculating it on every read.

### 5.3 INDB import

[`scripts.ingest_indb`](backend/scripts/ingest_indb.py) reads the published [Indian Nutrient Databank repository](https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-): `INDB.xlsx` (1,014 recipes in the verified import), `recipes.xlsx`, `recipes_names.xlsx`, `recipes_servingsize.xlsx`, and `recipe_links.xlsx`. It upserts `foods` by source and recipe code and replaces the corresponding ingredient rows. It preserves per-100 g and per-serving nutrient data, aliases, recipe links, attribution and ingredient source codes. The app does not import USDA tables or call a USDA API; some published INDB recipes use USDA-derived ingredient data alongside other sources. INDB product-use licensing remains to be confirmed.

## 6. Shared recommendation engine

[`rank`](backend/app/services/recommendation/engine.py) deduplicates by normalized name, then filters out zero-calorie candidates without usable nutrition, diet conflicts, apparent allergen matches, and avoided foods. It scores the rest with goal-specific weights for budget fit, protein, fibre, sugar, sodium, saturated fat, carbohydrates and cooking style, penalizing uncertain nutrition and boosting weights for active habit nudges. **Best**, **Better**, and **Good** are relative positions (up to three items each), not fixed score thresholds. Reasons and tweaks come from rules, not an LLM; no Prism call makes the ranking decision.

[`recommend_and_persist`](backend/app/services/recommendation/service.py) stores sessions and items, associates a follow-up when there are picks, and returns the shared [`Envelope`](backend/app/domain/models.py): `kind` (`restaurant` or `home`), optional `session_id`, `headline`, `summary`, `tiers`, `excluded`, `context`, optional `followup`, and `disclaimers`. Home preview uses the same contract without a persisted session. [`EnvelopeView`](frontend/src/components/Envelope.tsx) renders recommendations across Eat Out, Cook at home, Home options, and compact voice cards.

## 7. Daily nutrition and meal logging

[`TodayPage`](frontend/src/features/today/TodayPage.tsx) (`/today`) shows calories, macros, and confirmed meals by slot. Users can move between days, choose a date on the calendar (`/today?date=YYYY-MM-DD`), or return to Today. [`LogSheet`](frontend/src/features/today/LogSheet.tsx) supports date, slot, and location, then parses food text for review before saving. From Daily nutrition it starts on the selected day; from Habit Garden it starts on today. The UI limits dates using the browser's local day; the API uses the profile timezone (default `Asia/Kolkata`), which can differ near midnight.

1. `POST /api/intake/parse` returns parsed portions, matches or estimates, and an optional slot. Parsing does not write a log. The user can review items and quantities before confirming.
2. `POST /api/meals` accepts `MealLogIn`, including an optional `local_date` and `eaten_at`. For a past date without a timestamp, the backend uses the configured local meal time or a default for the slot. Future dates return `422` with `future_date`. The API returns `{meal_id, local_date, today}`; `today` always describes today, even for a historical write.
3. `GET /api/intake/today?date=YYYY-MM-DD` returns the selected day's totals and meals against the **current** targets, without live follow-ups or a current meal budget for past dates. Without `date`, it returns today's state. Totals are summed from stored meal items, not a `daily_intake` view. `DELETE /api/meals/{meal_id}` soft-deletes the entry and rebuilds habits; there is no edit endpoint.
4. The frontend keeps the current-day query (`api.today()`, `["today"]`) separate from dated reads (`api.intakeForDay(date)`, `["intake", date]`). Logging and deletion refresh the relevant day, timeline, habit, and next-pick data. A historical write can affect current growth, evidence, and nudges without incrementing today's totals or cancelling today's follow-ups.

Backdating uses the existing `meal_logs.local_date` and `eaten_at` columns; it does not need another migration. Relative dates in voice or natural-language meal text are not interpreted as historical log dates. See the [API regression test](backend/tests/test_api.py) for a backdated meal outside the recent 28-day window.

## 8. Meal follow-ups

- The [planner](backend/app/services/reminders/planner.py) schedules both home and restaurant follow-ups **120 minutes** later by default (`FOLLOWUP_DELAY_MIN`) and shifts the time to the end of quiet hours if needed. Default quiet hours are 22:00-07:30 in the profile timezone. Reminders expire **18 hours after the due time** by default (`FOLLOWUP_EXPIRES_HOURS`).
- An explicit choice stores the selected item on the reminder; the app can show a chosen meal before its follow-up is due. New recommendations cancel recent, unchosen scheduled follow-ups from the preceding 45 minutes. A standalone **current-day** log cancels eligible unchosen scheduled follow-ups from the preceding four hours. Neither rule cancels a protected, already chosen reminder.
- [`dispatcher.py`](backend/app/services/reminders/dispatcher.py) claims due reminders with `FOR UPDATE SKIP LOCKED`. `scheduled -> sending -> sent` makes the reminder visible in-app; subscribed devices can also get Web Push. The lifecycle also supports retry, failure, cancellation, expiry, answer and dismissal. The scheduler ticks every **30 seconds** by default (`SCHEDULER_INTERVAL_SEC`). For cron-based dispatch, disable `SCHEDULER_ENABLED` and call `POST /internal/dispatch` with `x-cron-secret`.
- In-app cards and push deep-link to `/today?log=<reminder_id>`. [`FollowupSheet`](frontend/src/features/today/FollowupSheet.tsx) lets the user confirm the dish and portion, log something else, or dismiss/skip. The [meal repository](backend/app/db/repos/meals.py) locks and answers the reminder in the same transaction that inserts the meal and items; a second confirmation cannot log it again.

## 9. Voice Lounge

[`VoiceOverlay`](frontend/src/features/voice/VoiceOverlay.tsx) is opened from the central mic or a feature shortcut. It supports recording, typed recovery, transcript review, and optional reply playback. English is the UI language; transcript and reply languages are independent of it and of each other.

1. The browser decodes its native recording and converts it to **16 kHz, mono, 16-bit PCM WAV** ([`wav.ts`](frontend/src/lib/wav.ts)) before the multipart `/api/voice/turn` upload. The backend uses Saaras v4 for transcription and can use Sarvam language detection when STT does not identify a language. `/api/voice/text` detects the typed language separately and returns text, not synthesized audio.
2. The [orchestrator](backend/app/services/voice/orchestrator.py) normalizes input to English for intent routing (Sarvam chat with a heuristic fallback). It routes to `home_meal`, `log_meal`, `food_question`, `intake_query`, `menu_scan`, or `smalltalk`. It reuses the recommendation and intake services. A logging turn returns editable items for confirmation rather than making a write. `menu_scan` returns an action card, not a linked background-scan session.
3. The reply is translated to the chosen reply language; **Auto** uses the detected input language. For supported spoken languages, the audio route can return Bulbul speech (v4 Flash or configured v3 fallback). The voice response is a **turn**, separate from the recommendation envelope: it includes `transcript`, `transcript_en`, `language`, `reply_language`, `intent`, `reply_text`, `reply_text_en`, optional `card`, and optional audio. A `reco` card nests the normal envelope; other cards are `log_confirm`, `intake`, or `action`.

## 10. Postgres schema and API

### 10.1 Schema and migrations

Apply the migrations in order. On startup, [`verify_schema`](backend/app/db/schema.py) checks for the tables and columns required by repository queries and fails with the missing names if they do not match. It does not apply migrations or validate data. The pre-v2 schema using `profiles.id` and `recommendation_sessions` is not compatible.

| Migration | Runtime contract |
|---|---|
| [001_core.sql](supabase/migrations/001_core.sql) | `profiles.user_id` (Supabase Auth UUID), `goals` (one active goal per user, targets in JSON), `foods` (bigint IDs), `food_ingredients`, `menu_scans`, `menu_items`, `reco_sessions`, `reco_items`, `push_subscriptions`, and `habit_events`. Also sets up the private menu bucket. |
| [002_intake_habits_reminders.sql](supabase/migrations/002_intake_habits_reminders.sql) | `meal_logs`, `meal_log_items` (logged nutrition, quantity, and provenance), `habit_profiles` (stats and insights JSON), and `reminders`. |
| [003_schema_fixes.sql](supabase/migrations/003_schema_fixes.sql) | Reconciles attribution, scan-session wiring, provenance constraints, and bucket settings. |
| [004_schema_alignment.sql](supabase/migrations/004_schema_alignment.sql) | Aligns INDB serving/100 g nutrient data, ingredient constraints, source metadata, and the profile birth-year constraint. |
| [005_habit_feedback.sql](supabase/migrations/005_habit_feedback.sql) | Adds `habit_profiles.feedback` plus avoided foods, cuisines, meal times, and history consent on `profiles`. |

Profile and goal edits live in **My profile** (`/me`). The backend computes targets from profile and goal, using Mifflin-St Jeor-style estimated resting energy when inputs are available. Users can override energy, macro, and fibre targets within validation constraints. Historical intake views are not historical goal snapshots.

### 10.2 HTTP contract

Application routes normally require a Supabase user access token in the `Authorization` bearer header. `GET /health` and `GET /api/push/public-key` are public; `/internal/dispatch` uses the cron secret instead. Application error bodies use `{"error":{"code":"...","message":"..."}}`. The running FastAPI app exposes the full request/response contract at `/docs`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Process liveness and API version. |
| GET | `/api/me` | Profile, active goal, public push key. |
| PUT | `/api/me/profile` | Save profile, optional goal selection and onboarding completion. |
| PUT | `/api/me/targets` | Override nutrition targets. |
| POST | `/api/menu-review` | Read uploaded photos or menu text into an editable list. |
| POST | `/api/verified-menu` | Rank the confirmed list and persist its recommendation. |
| POST | `/api/menu-scans` | Start an alternative background scan. |
| GET | `/api/menu-scans/{scan_id}` | Get scan state and completed result. |
| GET | `/api/home-preview` | Preview next picks without durable writes. |
| POST | `/api/home-choice` | Record a Home choice and its follow-up. |
| POST | `/api/home-recommendations` | Generate and persist Cook at home picks. |
| GET | `/api/recommendations/{session_id}` | Read a stored recommendation envelope. |
| GET | `/api/foods/{food_id}/reference` | Read matched recipe ingredients and serving weight. |
| GET | `/api/intake/today` | Read intake for today or the optional `date` query parameter. |
| POST | `/api/intake/parse` | Parse draft meal items and slot without logging. |
| POST | `/api/meals` | Confirm a meal (`201`), optionally on a past `local_date`. |
| GET | `/api/meals` | Read history with nested items (`days`: 1-3,650, default 7). |
| DELETE | `/api/meals/{meal_id}` | Soft-delete a meal. |
| GET | `/api/habits` | Read the habit profile, insight evidence, and feedback. |
| POST | `/api/habits/rebuild` | Recompute stats and insights. |
| PUT | `/api/habits/{insight_id}/feedback` | Mark a pattern accurate or inaccurate. |
| GET | `/api/reminders/{rid}` | Read follow-up details and choices. |
| PUT | `/api/reminders/{rid}/choice` | Save intended dish, without logging. |
| POST | `/api/reminders/{rid}/answer` | Confirm intake against an open reminder. |
| POST | `/api/reminders/{rid}/dismiss` | Dismiss or mark skipped without logging. |
| POST | `/api/reminders/test/followup` | Bring forward a scheduled follow-up outside production. |
| POST | `/api/voice/turn` | Process multipart audio; optional speech reply. |
| POST | `/api/voice/text` | Process typed input, without speech synthesis. |
| GET | `/api/push/public-key` | Read the public VAPID key. |
| POST | `/api/push/subscribe` | Register a push subscription. |
| POST | `/api/push/unsubscribe` | Remove a push subscription. |
| POST | `/api/push/test` | Send a test notification. |
| POST | `/internal/dispatch` | Dispatch due reminders from trusted cron. |

## 11. Living Sage frontend

[`main.tsx`](frontend/src/main.tsx) bootstraps the session, registers the service worker, and sets up React Router and TanStack Query. [`App.tsx`](frontend/src/App.tsx) owns navigation, onboarding gating, lazy feature routes, and the Voice Lounge. Screen names can differ from their route or component names:

| Screen or journey | Route | Component |
|---|---|---|
| Home / What should I eat next? | `/` | [`HomePage`](frontend/src/features/home/HomePage.tsx) |
| Eat Out / At the table | `/scan` | [`ScanPage`](frontend/src/features/scan/ScanPage.tsx) |
| Cook at home | `/cook` | [`CookPage`](frontend/src/features/cook/CookPage.tsx) |
| Daily nutrition (Today or a selected date) | `/today` | [`TodayPage`](frontend/src/features/today/TodayPage.tsx) |
| Habit Garden | `/habits` | [`HabitsPage`](frontend/src/features/habits/HabitsPage.tsx) |
| My profile (Me) | `/me` | [`MePage`](frontend/src/features/me/MePage.tsx) |
| Get to know you | App gate before profile completion | [`Onboarding`](frontend/src/features/onboarding/Onboarding.tsx) |
| Voice Lounge | Global overlay, not a route | [`VoiceOverlay`](frontend/src/features/voice/VoiceOverlay.tsx) |

[`lib/api.ts`](frontend/src/lib/api.ts) attaches the session token and maps API errors; [`lib/types.ts`](frontend/src/lib/types.ts) models frontend payloads. [Living Sage primitives](frontend/src/design-system/Food.tsx), the [SVG mascot](frontend/src/components/mascot/Mascot.tsx), and [English UI copy](frontend/src/i18n/en.ts) replace the retired clay/WebGL presentation. The [service worker](frontend/public/sw.js) caches the shell and selected static assets, not authenticated API responses or offline meal writes. Demo data is available only in the dev server with `VITE_DEMO_MODE=true`; production does not silently fall back to it.

## 12. Identity, privacy, and known limits

- **Anonymous sign-in:** enable it in Supabase Auth and set `VITE_SUPABASE_URL` plus `VITE_SUPABASE_ANON_KEY` (or `VITE_SUPABASE_PUBLISHABLE_KEY`). The frontend first restores an existing session, otherwise shares one in-flight anonymous sign-in. Bad configuration or failed sign-in is shown with a retry before the authenticated app renders. The backend checks signature, project issuer, `authenticated` audience and role, and UUID subject. It uses project JWKS for asymmetric signing or `SUPABASE_JWT_SECRET` for configured legacy HS256 projects. Keep the dev auth bypass off in deployments.
- **Data boundaries:** user-scoped API queries use the authenticated user ID and user tables have RLS read policies. The browser uses its public project key for Auth, not direct meal writes or menu storage. Database credentials, the Supabase service role, Sarvam credentials, and the private VAPID key stay server-side.
- **Provider and retention boundaries:** menu photos can be sent to Sarvam Document AI, and voice audio, transcripts, or food context can be sent to the relevant Sarvam services. The app does not persist raw voice audio or a conversation-history table. The background scan API can retain uploaded menu images in private Storage; there is no automatic image purge. Onboarding records a history-consent preference; there is no full account deletion, account export, or storage-purge workflow. Individual meals can be removed from views with soft deletion.
- **Operational limits:** verify live Document AI and non-default TTS voices with project credentials, and test push on target devices (on iOS, use the installed home-screen PWA). See the [Living Sage verification notes](docs/redesign/VERIFICATION.md) for what has and has not been exercised. There is no real-time speech streaming, Realtime scan status, or durable scan worker.
