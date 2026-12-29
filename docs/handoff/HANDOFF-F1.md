# HANDOFF-F1
## Summary (≤10 lines)
F1 client foundations, delivered together with F2 as one corrected overlay (`BiteMe-F1-F2-combined.zip` + `scripts/apply_f1_f2.py`). Supersedes the earlier F1 review overlay.
Fixes in this revision: `App.tsx` import-without-mount (breaks `tsc -b` under `noUnusedLocals`), generated `contracts.ts` that typed `RecoItemCard.source_chip` as a string literal, `active.data` narrowing in the resume banner, TS parameter properties in `RuntimeError`, single-use IndexedDB connections, and a toast without fixed positioning.
Included: hand-maintained v3 types, authenticated SSE with Last-Event-ID resume and IndexedDB event cache, `useAction` (idempotency, optimistic rollback, confirmation header, undo toast), offline confirm-log queue with Background Sync wake-up, resume banner with Retry/Cancel, resumable meal log. Feature-flagged (`VITE_RUNTIME_V3`, default off).
Not an acceptance sign-off: no browser, live backend or full project build was run here (see Tests).

## Files added / changed (path — purpose)
- frontend/src/lib/runtime/contracts.ts — v3 enums, EventEnvelope, Nutrition, cards, TaskSummary, ActionResponse (from vocab.py/contracts.py).
- frontend/src/lib/runtime/flags.ts — `RUNTIME_ENABLED`.
- frontend/src/lib/runtime/client.ts — bearer transport, `RuntimeError`, `currentAccount`, `isRetryable`.
- frontend/src/lib/runtime/store.ts — IndexedDB key/value (`biteme-runtime`), shared connection.
- frontend/src/lib/runtime/sse.ts — incremental SSE parser.
- frontend/src/lib/runtime/useTaskStream.ts — resumable task observation.
- frontend/src/lib/runtime/useAction.ts — actions, undo, offline queue.
- frontend/src/components/RuntimeFoundation.tsx, RuntimeLog.tsx, runtime.css — runtime UI.
- frontend/tests/f1.test.mjs — SSE parser tests.
- scripts/apply_f1_f2.py — idempotent wiring of App.tsx, sw.js, .env.example, CONTRACTS.md.
- docs/contracts/F1-F2.md — CONTRACTS §14/§15 source; docs/handoff/HANDOFF-F1.md — this file.

## Public interfaces (signatures, routes, event types, action names) — also merged into CONTRACTS.md
CONTRACTS §14. Routes used (unchanged): GET /api/tasks/active, GET /api/tasks/{id}, GET /api/tasks/{id}/events, POST /api/tasks/{id}/resume, POST /api/tasks/{id}/cancel, POST /api/actions/{name}, POST /api/actions/{action_id}/undo. Actions used: draft_log, confirm_log, undo. Client events: `biteme:undo`, `biteme:queue`, worker message `biteme:sync`, sync tag `biteme-f1-writes`.

## DB changes (migrations applied, new columns used)
None. Browser IndexedDB `biteme-runtime` v1, store `state`; keys prefixed by Supabase user id. The earlier overlay's `biteme-f1` database is no longer used (unsynced items there are not migrated).

## Env vars added
`VITE_RUNTIME_V3` (frontend, default false).

## Decisions made + reason
- Queue only reviewed v3 drafts with key `confirm:<draft_id>`: legacy POST /api/meals is not idempotent; backend confirm_log replays per key and rejects re-confirming a draft.
- Service worker never holds a token; it wakes open windows, which drain with the current session. Every queued send checks the account (`owner`).
- Flag default off: supplied `backend/app/main.py` registers only v1 routers and `deps.current_user_id` accepts only the test debug header, so v3 routes need the merge before the UI can call them.
- Native types hand-written instead of generated (the generator caused the `source_chip` defect).
- Undo toast shows min(10 s, server expiry); backend undo window stays 30 s (B3).

## Deviations from ARCHITECTURE-v3.1 (and why)
- Closed-app delivery: Background Sync wakes open clients only; with all windows closed the queue drains on next launch/`online`.
- First-time offline text is saved locally but needs a connection to be reviewed (draft_log is server-side).
- Waiting-user tasks needing input (menu review edits, confirm cards) are listed and observable but their input UIs come in F4/F6.
- Existing screens still use the v1 client; migration to `useAction` per screen happens in F3–F6.

## Tests: what ran, results (honest); what could not run
Ran (Node 24.22.1, TypeScript 6.0.2):
- `node --test tests/f1.test.mjs tests/f2.test.mjs` → 10 passed, 0 failed.
- Strict type-check of all overlay files (project flags: strict, noUnusedLocals, noUnusedParameters, isolatedModules, react-jsx) → 0 errors. Caveat: React, TanStack Query, `lib/config.ts`, `lib/supabase.ts` and Vite env were minimal local shims, not the project's real declarations.
- `scripts/apply_f1_f2.py` on fixture repos: clean repo, earlier-F1 state (import without mount + old §14/§15 + stale F2 files), duplicate mounts, unexpected App.tsx (fails safely, no write); second run reports "Already applied". sw.js handler passes `node --check`.
Not run: `npm run typecheck/build/lint`, existing unit tests, Playwright, browser IndexedDB/Background Sync, live SSE/Supabase/v3 backend.

## Open issues / TODO for later phases
- Backend merge (blocking for enabling the flag): call `install_v3(app)` in main.py, override `current_user_id` with the Supabase JWT dependency, CORS for `Last-Event-ID`/`Idempotency-Key`/`X-Action-Channel`/`X-Confirm` (main.py allows `*`).
- Validate in a browser: reload mid-task resumes; offline confirm syncs later; undo toast for a reversible action; account switch; 320/390 px layouts.
- Multi-tab drain is single-flight per tab only; server idempotency prevents duplicates but two tabs may both send.
- Purge cached events/drafts of other accounts on sign-out (F6 profile work).

## How to run / verify this phase
1. `git checkout -b feat/frontend-f1-f2` on feat/p2MC; extract the zip at the repo root (overwrites earlier F1/F2 overlay files).
2. `python scripts/apply_f1_f2.py --check`, then `python scripts/apply_f1_f2.py`; review `git diff`.
3. `cd frontend && npm install && npm run typecheck && npm run build && npm run lint && npm run test:unit && node --test tests/f1.test.mjs tests/f2.test.mjs`.
4. With the flag off, the app must behave exactly as before (regression: `npm run test:mobile`).
5. After the backend merge set `VITE_RUNTIME_V3=true` and verify the acceptance items above.
