# BiteMe.ai v3.1 — Build Phases

Each phase file in `phases/` is a **self-contained prompt**: paste it into a new chat with the listed attachments and it works without this conversation.

**Always attach:** latest repo (zip), `ARCHITECTURE 2.md`, `ARCHITECTURE-v3.1-intelligence.md`, `migrations/001–011`, `docs/CONTRACTS.md` (from B1 on), and all `docs/handoff/HANDOFF-*.md` so far.

**Context transfer:** each phase ends by writing `docs/handoff/HANDOFF-<PHASE>.md` and updating `docs/CONTRACTS.md`. The next phase reads only those plus the repo — no chat memory needed.

| Phase | Track | Title | Depends on |
|---|---|---|---|
| B0 | Backend | Sarvam capability spike | none |
| B1 | Backend | Schema 006–009 + contracts + domain enums + repositories (**done** — see HANDOFF-B1) | B0 |
| B2 | Backend | Food knowledge base: INDB + USDA ingest and Nutrition Resolver (**code done — data run pending**, see HANDOFF-B2) | B1 |
| B3 | Backend | Task engine, outbox, Action Registry, undo (**done as overlay** — see HANDOFF-B3; v1 merge pending) | B2 |
| B4 | Backend | Live harness: router, tools, orchestrator, verifier, recommendations v3 (**done as overlay** — see HANDOFF-B4; live Sarvam calls + v1 merge pending) | B3 |
| B5 | Backend | Menu scan on Document AI Extract (**done as overlay** — see HANDOFF-B5; live Document AI run + v1 merge pending) | B4 |
| B6 | Backend | Nutrition research agent on Sarvam Managed Agents (**done as overlay** — see HANDOFF-B6; live Managed Agents run (s07) + v1 merge pending) | B5 |
| B7 | Backend | Voice gateway: streaming STT → orchestrator → streaming TTS (**done as overlay** — see HANDOFF-B7; live Saaras/Bulbul latency run + v1 merge pending) | B6 |
| B8 | Backend | Location, memory, context preferences, precomputed picks (**done as overlay** — see HANDOFF-B8; live IP-geo provider + v1 merge pending) | B7 |
| B9 | Backend | Hardening, observability, eval gate, docs (**done as overlay** — see HANDOFF-B9; live Sarvam/Supabase validation + v1 merge pending) | B8 |
| F1 | Frontend | Foundations: task streams, actions, resume, offline | B9 (or B3 minimum) |
| F2 | Frontend | Nutrition provenance UI and upgrade-in-place | F1 |
| F3 | Frontend | Cook / Eat Out / Home with progressive envelopes | F2 |
| F4 | Frontend | Menu scan review on Extract | F3 |
| F5 | Frontend | Voice Lounge (Aurora, light) with streaming | F4 |
| F6 | Frontend | Assistant text chat, memory & profile, location consent | F5 |
| F7 | Frontend | Polish, accessibility, performance | F6 |

**Frontend track** can start after B3 for F1, but full features need B9. Backend phases are strictly sequential.
