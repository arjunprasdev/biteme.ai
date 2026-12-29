# BiteMe.ai v3.1 — build pack

| Path | What |
|---|---|
| `ARCHITECTURE-v3.1-intelligence.md` | Target architecture (v3 + v3.1 changes + §13 schema alignment) |
| `BUILD-PHASES.md` | Phase index (backend B0–B9, frontend F1–F7) |
| `phases/PHASE-*.md` | Self-contained prompt per phase |
| `migrations/006–008_*.sql` | v3.1 migrations; run after your v1 `001–005` |
| `backend/spikes/` | Phase B0 code: Sarvam capability spikes, offline tests, `run_all.py` |
| `backend/.env.example.b0-additions` | Env vars to merge into `.env.example` |
| `docs/CONTRACTS.md` | Contract skeleton (intents, provenance, Sarvam provider facts) — B1 finalises |
| `docs/handoff/HANDOFF-B0.md` | B0 handoff (live spikes not yet run; deviations for B1) |

Not included: your v1 migrations `001–005` (unchanged, use your copies) and `ARCHITECTURE 2/3.md`.

Fix in this pack vs the earlier 007: the unique URL index on `nutrient_sources` now applies to web pages only,
because the four USDA dataset rows share the same landing URL and would have failed the seed insert.
