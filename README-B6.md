# BiteMe.ai — Backend Phase B6 overlay

Cumulative overlay: B5 overlay + B6 (nutrition research agent on Sarvam Managed Agents, migration 011).
Copy `backend/`, `docs/`, `phases/` and `supabase/` over the repository at the B5 state, apply
`supabase/migrations/011_research_agent.sql`, then run `python -m scripts.seed_trusted_domains --dsn "$DATABASE_URL"`.
Read `docs/handoff/HANDOFF-B6.md`; contracts in `docs/CONTRACTS.md` §10.
Without `BITEME_RESEARCH_AGENT_ID` the app behaves exactly as B5 (labelled estimates, no research tasks).
