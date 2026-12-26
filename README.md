# BiteMe.ai — Drop 1

A multilingual food companion that learns your habits. **Drop 1** covers: Supabase anonymous sign-in, onboarding + active goal,
the Solar Clay home with the living 3D morph, the Aurora Light voice mode (Sarvam speech in 22 Indian languages, spoken reply in 11),
menu scan (multi-page) → Best / Better / Good with the live card, and **real Web Push** to the phone's notification banner.
Drop 2 adds home-meal recommendations, Today's intake + logging, the habit profile builder and the 2-hour follow-up reminders.

```
backend/   FastAPI + sarvamai + psycopg   (layout follows ARCHITECTURE.md §10)
frontend/  React + Vite + TypeScript PWA   (Solar Clay light, Aurora Light voice, react-three-fiber morph)
supabase/migrations/001_biteme_init.sql
```

## 1. Supabase (≈10 min)
1. Create a project at supabase.com (region: Mumbai `ap-south-1`).
2. **Authentication → Sign In / Providers → enable "Allow anonymous sign-ins"**.
3. **SQL Editor** → paste `supabase/migrations/001_biteme_init.sql` → Run. (Creates tables, RLS, Realtime on `menu_scans`, private `menu-images` bucket.)
4. Collect: Project URL, **publishable/anon key** (frontend), **service_role/secret key** (backend only), and
   **Database → Connect → Session pooler** connection string (backend `DATABASE_URL`).
   If your project still uses the legacy JWT secret, also copy it to `SUPABASE_JWT_SECRET`; otherwise the backend verifies tokens via JWKS automatically.

## 2. Backend
```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                       # fill SARVAM_API_KEY, SUPABASE_*, DATABASE_URL
python -m scripts.gen_vapid                # paste VAPID keys into backend/.env (+ public key into frontend/.env)

# Nutrition data (INDB)
git clone https://github.com/lindsayjaacks/Indian-Nutrient-Databank-INDB-.git ../INDB
python -m scripts.ingest_indb --dir ../INDB --inspect     # check the real headers first
python -m scripts.ingest_indb --dir ../INDB               # import (use --map field=Header if a field isn't auto-mapped)
python -m scripts.generate_aliases --langs ta-IN,hi-IN,kn-IN --limit 300   # native-script dish names (uses Sarvam credits)
# Optional while INDB is pending: python -m scripts.ingest_indb --demo  (28 labelled demo dishes, shown as "Rough estimate")

python -m scripts.smoke_test               # DB + every Sarvam API
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000     # http://localhost:8000/docs
```

## 3. Frontend
```bash
cd frontend
npm install
cp .env.example .env                       # VITE_API_URL, VITE_SUPABASE_URL, VITE_SUPABASE_ANON_KEY, VITE_VAPID_PUBLIC_KEY
npm run dev                                # http://localhost:5173
```

## 4. Testing on a phone (mic, camera and push need HTTPS)
- Quickest: `npx cloudflared tunnel --url http://localhost:5173` and another tunnel for `:8000`; set `VITE_API_URL` to the API tunnel and add the web tunnel URL to backend `CORS_ORIGINS`.
- **Android Chrome:** open the URL → Me → "Enable & send a test notification" → it appears in the notification banner.
- **iPhone (iOS 16.4+):** Safari → Share → **Add to Home Screen** → open BiteMe.ai from the home screen → enable notifications. (Apple only allows web push for installed web apps.)

## Data & honesty notes
- Nutrition tiers shown on every dish: *Declared by restaurant* (FSSAI menu labels) → *Reference recipe* (INDB) → *Rough estimate* (Sarvam 105B). No USDA API or files are used by BiteMe; INDB itself cites IFCT, UK CoFID and USDA FDC for some ingredients (credited in `foods.attribution`).
- INDB is published as open-access but no explicit data licence was found — confirm product use with Anuvaad before going beyond the hackathon.
- Not verified without your keys: Doc AI result shape, `text.transliterate` availability (falls back to translate), Bulbul v4 persona IDs beyond en/hi (falls back to bulbul:v3).
