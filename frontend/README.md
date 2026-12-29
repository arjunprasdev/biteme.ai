# BiteMe.ai — frontend

React + Vite + TypeScript PWA. Full setup (Supabase, backend, phone testing) is in the [root README](../README.md);
flows and contracts are in [ARCHITECTURE.md](../ARCHITECTURE.md).

```bash
npm install
npm run dev        # http://localhost:5173 — /api is proxied to http://localhost:8000
npm run build      # tsc -b + vite build
```

Only in development, with `VITE_DEMO_MODE=true`, the app runs on in-browser sample data
(`src/lib/mock.ts`). Supplying only one setting shows a configuration error instead of silently making unauthenticated
API requests.
Mascot states side by side: `/?lab=1` (SVG only).

| Env var | Purpose |
|---|---|
| `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY` or `VITE_SUPABASE_PUBLISHABLE_KEY` | Supabase authentication with Google, GitHub, or email/password. Disable anonymous sign-ins in Supabase Authentication. The access token is sent to the API as a Bearer token. Both URL and key are required. |
| `VITE_API_BASE` (alias `VITE_API_URL`) | API origin; leave empty to use the same origin / the Vite proxy |
| `VITE_DEMO_MODE` | `true` enables the in-browser sample backend in development only |

Layout: `src/features/*` (pages: home, scan, cook, today, me, onboarding, voice), `src/components/Envelope.tsx`
(the one recommendation renderer used by pages and the voice overlay), `src/lib/api.ts` (typed client; types in
`src/lib/types.ts` mirror `backend/app/domain/models.py`), `public/sw.js` (offline shell + Web Push).

For first visits to deep links, configure the static host to serve the app shell for client routes (including /reco/:id and /today?log=…). Keep API and asset requests outside that rewrite. Back/Forward and reload restore the current browser history entry; opening the root in a fresh tab starts a new journey.
