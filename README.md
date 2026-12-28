# BiteMe.ai

A goal-aware, multilingual food companion for eating out and at home. Snap a menu (multi-page) and get
**Best / Better / Good** picks for your goal and what you've already eaten today; ask what to cook; log meals by
text, voice or one tap; get a follow-up about two hours after a recommendation (Web Push + in-app inbox). A habit
profile learns from what you actually eat and shapes the next recommendation.

```
backend/   FastAPI + psycopg 3 + Sarvam AI REST   (routes -> services -> repos; see ARCHITECTURE.md §1.1)
frontend/  React + Vite + TypeScript PWA          (TanStack Query, framer-motion, SVG companion)
supabase/migrations/   001_core.sql -> … -> 005_habit_feedback.sql (v2) -> 006_v3_runtime.sql -> 007_food_graph.sql -> 008_context_personalisation.sql
```


See [ARCHITECTURE.md](ARCHITECTURE.md) for the flows, state machines and design decisions.

**v3.1 build (in progress):** shared interfaces live in [docs/CONTRACTS.md](docs/CONTRACTS.md); each phase leaves
notes in [docs/handoff/](docs/handoff/). Phase B0's Sarvam capability spikes are in
[backend/spikes/](backend/spikes/README.md) (`cd backend && python -m spikes.run_all`).

## 1. Database (Supabase)
1. Create a project at supabase.com (region: Mumbai `ap-south-1`).
2. **Authentication → Sign In / Providers → enable "Allow anonymous sign-ins"**.
3. **SQL Editor** → run, in order: `001_core.sql`, `002_intake_habits_reminders.sql`, `003_schema_fixes.sql`,
   `004_schema_alignment.sql`, `005_habit_feedback.sql`, then the v3.1 files `006_v3_runtime.sql`,
   `007_food_graph.sql` (enables `pgvector`) and `008_context_personalisation.sql`. Every file is idempotent.
   Existing v2 projects that ran 001-003 need 004 and 005; existing v1/v2 projects need 006-008 before deploying
   this backend (it refuses to start if they are missing). `cd backend && python -m scripts.check_migrations
   --database-url <fresh db>` applies all files twice to prove they run cleanly.
   The pre-v2 schema (`001_biteme_init.sql`, with `profiles.id` / `recommendation_sessions`) is not compatible;
   `001_core.sql` stops with an error if it finds it. Drop those tables (or use a fresh project) first.
4. Collect: Project URL, **publishable/anon key** (frontend), **service_role/secret key** (backend only), and
   **Database → Connect → Session pooler** connection string (backend `DATABASE_URL`).
   If your project still uses the legacy JWT secret, also set `SUPABASE_JWT_SECRET`; otherwise tokens are verified via JWKS.

## 2. Backend
```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                          # DATABASE_URL, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, SARVAM_API_KEY, CORS_ORIGINS
python -m scripts.gen_vapid                   # paste VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY into backend/.env

python -m scripts.seed_demo_foods             # 46 labelled demo dishes so every flow works today ("Demo value")

# Nutrition data (INDB) — adds reference recipes next to the demo rows
git clone https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-.git ../INDB
python -m scripts.ingest_indb --dir ../INDB --inspect     # inspect actual repository workbook headers
python -m scripts.ingest_indb --dir ../INDB --dry-run     # map all 1,014 recipes, show samples, no writes
python -m scripts.ingest_indb --dir ../INDB               # import recipes, per-serving nutrition, aliases, ingredients and links
python -m scripts.generate_aliases --limit 300            # optional: regional/romanised dish names (uses Sarvam credits)

python -m scripts.smoke_test                  # DB + chat, translate, TTS, STT (add --menu menu.jpg --voice clip.wav)
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000  # http://localhost:8000/docs
```
Text flows (home recommendations, meal parsing, typed voice) fall back to heuristics when `SARVAM_API_KEY` is empty.
Errors are always `{"error": {"code", "message"}}`.

Tests: `cd backend && python -m pytest -q` (engine, parsing, logging → Today → habits, reminder lifecycle, menu
pipeline, API). They run on in-memory repositories (`tests/fakes.py`) seeded from `data/demo_foods.csv`.

## 3. Frontend
```bash
cd frontend
npm install
cp .env.example .env      # VITE_SUPABASE_URL, VITE_SUPABASE_ANON_KEY, VITE_API_BASE (empty = same origin / Vite proxy)
npm run dev               # http://localhost:5173  (/api is proxied to :8000)
npm run build             # type-check + production build
```
- **Demo mode:** in the development server only, with `VITE_DEMO_MODE=true`, the app runs on in-browser sample data.
  For real sign-in, set both `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` (or the publishable-key alias) and
  enable anonymous sign-ins under Supabase Authentication. Partial/malformed settings now stop at a visible config error.
- Mascot states side by side: `http://localhost:5173/?lab=1` (add `&svg=1` for the 2D fallback).
- The VAPID public key is fetched from the API (`GET /api/push/public-key`); the frontend needs no push key.

## 4. Testing on a phone (mic, camera and push need HTTPS)
- Quickest: `npx cloudflared tunnel --url http://localhost:5173` and another tunnel for `:8000`; set `VITE_API_BASE`
  to the API tunnel and add the web tunnel URL to backend `CORS_ORIGINS`.
- **Android Chrome:** open the URL → Me → *Enable notifications* → *Test push*.
- **iPhone (iOS 16.4+):** Safari → Share → **Add to Home Screen** → open BiteMe.ai from the icon → enable notifications.
- **Me → Test follow-up** makes the latest recommendation's follow-up due in ~20 s (disabled when `APP_ENV=prod`).

## Deployment notes
- One API instance runs the reminder scheduler in-process (`SCHEDULER_ENABLED=true`). For several instances or
  serverless, disable it and call `POST /internal/dispatch` with `x-cron-secret` every minute (see the pg_cron
  snippet at the end of `002_intake_habits_reminders.sql`).
- Menu-scan jobs run in-process: if the API restarts mid-scan, that scan stays in progress and the user re-scans.

## Data & honesty notes
- Nutrition provenance is shown on every dish: *Restaurant-declared* → *INDB reference* → *Demo value* →
  *AI estimate* (Sarvam-105B, marked ≈). BiteMe does not import USDA composition tables or call a USDA API; the
  INDB recipes themselves use ingredients from IFCT, UK CoFID and USDA FDC (credited in `foods.attribution`).
  The source ingredient codes are preserved in `food_ingredients.source_food_code` for traceability.
- INDB is published as open-access but no explicit data licence was found — confirm product use with Anuvaad
  before going beyond the hackathon.
- The importer uses the public repository at
  [lindsayjaacks/Indian-Nutrient-Databank-INDB-](https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-).
  It stores per-serving values and the complete workbook nutrient rows, recipe ingredients, `primarysource`, and
  OSR recipe links; the application uses its macro fields for ranking and logging.
- Adults only (18+); targets never go below the estimated BMR; allergies and diet are hard filters; not medical advice.
- Not verified without live keys: Document AI REST paths/result shape, Bulbul v4 persona IDs beyond en/hi (falls back to bulbul:v3).
