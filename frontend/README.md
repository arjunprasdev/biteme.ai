# BiteMe.ai — frontend

React + Vite + TypeScript PWA. Full setup (Supabase, backend, phone testing) is in the [root README](../README.md);
flows and contracts are in [ARCHITECTURE.md](../ARCHITECTURE.md).

```bash
npm install
npm run dev        # http://localhost:5173 — /api is proxied to http://localhost:8000
npm run build      # tsc -b + vite build
```

Without `VITE_SUPABASE_URL` (or with `VITE_DEMO_MODE=true`) the app runs on in-browser sample data (`src/lib/mock.ts`).
Mascot states side by side: `/?lab=1` (add `&svg=1` for the 2D fallback).

| Env var | Purpose |
|---|---|
| `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY` | Anonymous sign-in; the access token is sent to the API as a Bearer token |
| `VITE_API_BASE` (alias `VITE_API_URL`) | API origin; leave empty to use the same origin / the Vite proxy |
| `VITE_DEMO_MODE` | `true` forces the in-browser sample backend |

Layout: `src/features/*` (pages: home, scan, cook, today, me, onboarding, voice), `src/components/Envelope.tsx`
(the one recommendation renderer used by pages and the voice overlay), `src/lib/api.ts` (typed client; types in
`src/lib/types.ts` mirror `backend/app/domain/models.py`), `public/sw.js` (offline shell + Web Push).
