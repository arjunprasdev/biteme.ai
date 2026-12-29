# BiteMe.ai — Phase B1 overlay

Copy over the repo root (paths match). Read `docs/handoff/HANDOFF-B1.md` first — it lists the three merge steps
that need the real repo (`app.domain.models` re-export, repos package `__init__`, requirements).

- `supabase/migrations/006–009` — apply after your existing 001–005.
- `backend/tests/db/v1_baseline/` — copies of 001–005 used only by the plain-Postgres test harness. Your repo's own files stay authoritative.
- `phases/` — corrected prompts for B2 onwards. `docs/` — architecture rev B1, CONTRACTS (final), handoffs B0/B1.
