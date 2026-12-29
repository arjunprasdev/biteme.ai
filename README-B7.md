# BiteMe.ai — B7 overlay (Voice gateway)
Cumulative overlay: B0–B6 plus B7. Copy over the repo root (same layout: `backend/`, `docs/`, `supabase/`, `phases/`).
- Read `docs/handoff/HANDOFF-B7.md` first (what ran, what did not, merge steps).
- No new migration (001–011 unchanged).
- Merge env: append the `# B7` block of `backend/.env.example.b0-additions` to `backend/.env.example`.
- Required on merge: `services["ws_auth"]` = v1 Supabase JWT verifier (see CONTRACTS §11.1).
B7 files new/changed vs B6: see "Files added / changed" in HANDOFF-B7.
