# BiteMe.ai — Drop 2

A goal-aware food companion for eating out and at home. It uses Python FastAPI, React, Vite and TypeScript (PWA), Supabase, and Sarvam AI.

**Drop 2 adds:** home-meal recommendations, Today's intake and meal logging (text, voice, and one tap from any recommendation),
a habit profile that learns from what you actually eat, durable two-hour follow-ups delivered as phone notifications, and the
redesigned 3D mascot. Its listening and speaking states are clearly different.

See **docs/ARCHITECTURE.md** for every flow, state machine and contract.

## Quick look (no backend)
```bash
cd frontend && npm install && npm run dev      # runs on in-browser sample data (VITE_DEMO_MODE / no Supabase URL)
# mascot states side by side:  http://localhost:5173/?lab=1   (add &svg=1 for the 2D fallback)
```

## Full setup
1. **Supabase**: create a project → Authentication → enable *Anonymous sign-ins* → SQL editor: run
   `supabase/migrations/001_core.sql` then `002_intake_habits_reminders.sql`.
2. **Backend**
   ```bash
   cd backend && python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
   cp .env.example .env              # fill DATABASE_URL, SUPABASE_URL, SARVAM_API_KEY
   python scripts/gen_vapid.py       # paste VAPID keys into .env
   python scripts/seed_demo_foods.py # 44 labelled demo dishes so everything works today
   python scripts/smoke_test.py      # verifies chat, translate, TTS (add menu.jpg / voice.wav args for Doc AI / STT)
   uvicorn app.main:app --reload --port 8000
   ```
3. **INDB** (replaces demo values where matched):
   ```bash
   git clone https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-.git ../INDB
   python scripts/ingest_indb.py --dir ../INDB --inspect     # check real headers first
   python scripts/ingest_indb.py --dir ../INDB --dry-run
   python scripts/ingest_indb.py --dir ../INDB
   ```
4. **Frontend**: `cp .env.example .env` → set `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY` → `npm run dev`.
5. **Phone testing** (mic, camera and push need HTTPS): deploy the frontend (for example, Vercel) and API (for example, Render/Railway), or tunnel
   with `cloudflared tunnel --url http://localhost:5173`. On iPhone: Share → *Add to Home Screen*, open from the icon, then
   Me → Enable notifications. Use **Me → Test follow-up** to receive a real follow-up in about 20–50 seconds.

## Tests
```bash
cd backend && python -m pytest -q     # 16 tests: engine, parsing, logging→Today→habits, reminder lifecycle, menu pipeline, API
cd frontend && npm run build
```

## Known limits
- Not verified against live Supabase or Sarvam in this drop (no credentials in the build environment); see ARCHITECTURE §7.
- Menu-scan jobs run in-process: if the API restarts mid-scan, that scan stays in progress and the user re-scans. Reminders are durable.
- Push on iOS requires the Home Screen web app (iOS 16.4+).
- Not medical advice. Users with conditions see a disclaimer.
