# BiteMe.ai — B8 overlay (Location, memory, context preferences, home picks)
Cumulative overlay: B0–B7 plus B8. Copy over the repo root (same layout: `backend/`, `docs/`, `supabase/`, `phases/`).
- Read `docs/handoff/HANDOFF-B8.md` first (what ran, what did not, merge steps).
- No new migration (001–011 unchanged).
- Merge env: append the `# B8` block of `backend/.env.example.b0-additions` to `backend/.env.example`.
- Merge: wire v1's habit builder as services["habit_rebuild"]; it now runs before the B8 context-preference rebuild.
