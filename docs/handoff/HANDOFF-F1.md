# HANDOFF-F1
## Summary
Review overlay for F1 foundations, against feat/p2MC and HANDOFF-B9. Typed v3 contracts, authenticated SSE replay, durable local event history, generic action hook, undo UI, and resumable v3 meal draft/confirmation queue are included. Existing v1 screens and routes are preserved. This is a partial implementation, not an acceptance sign-off. F2 remains gated on review and integration validation.
## Files added / changed (path — purpose)
- frontend/src/lib/runtime/contracts.ts — wire enums, nutrition, cards and task/action shapes.
- frontend/src/lib/runtime/client.ts — bearer-authenticated transport and account check.
- frontend/src/lib/runtime/store.ts — IndexedDB state operations.
- frontend/src/lib/runtime/sse.ts — incremental SSE parser.
- frontend/src/lib/runtime/useTaskStream.ts — resumable observation, retry and event persistence.
- frontend/src/lib/runtime/useAction.ts — idempotent actions, optional optimism, undo signal, queue.
- frontend/src/components/RuntimeFoundation.tsx — active task banner, progress, undo, error UI.
- frontend/src/components/RuntimeLog.tsx — experimental persisted meal draft and queue confirmation.
- frontend/src/App.tsx — mount runtime panel.
- frontend/public/sw.js — sync message to authenticated clients.
- frontend/tests/f1.test.mjs — parser tests.
- frontend/.env.example — opt-in runtime flag (if existing file, preserved and appended).
- docs/CONTRACTS.md — section 14; docs/handoff/HANDOFF-F1.md — this file.
## Public interfaces (signatures, routes, event types, action names) — also merged into CONTRACTS.md
See section 14. Existing backend endpoints: GET /api/tasks/active, /api/tasks/{id}, /events; POST /api/actions/{name}, /api/actions/{id}/undo. No new server routes. draft_log and confirm_log use v3 contract. No legacy response changes.
## DB changes (migrations applied, new columns used)
None; IndexedDB database biteme-f1, object store state. No SQL applied.
## Env vars added
VITE_RUNTIME_V3=true enables review panel; default false. Existing VITE_API_BASE and Supabase settings retained.
## Decisions made + reason
Legacy create_meal route ignores idempotency header; automatic offline retry could double-log. Confirm only a reviewed v3 draft using deterministic confirm key. Do not persist JWT in worker. Feature flag protects existing users because backend/app/main.py does not install v3. Preserve Solar Clay classes and avoid redesign.
## Deviations from ARCHITECTURE-v3.1 (and why)
Service worker wakes an authenticated window; cannot send while all windows closed. New log panel does not replace or preserve editable legacy LogSheet portions; offline first-time text remains a draft until online review. Runtime panel observes task progress but does not yet implement task resume input/cancel UI; generic action supports explicit confirmation header but confirmation dialog not wired broadly. No account-switch cache purge yet. Generic optimistic callback is available but not wired into existing mutations. Full per-action argument typing and retry/discard queue UI remain open.
## Tests: what ran, results (honest); what could not run
Node 24: node --test tests/f1.test.mjs: 3 passed. node --check public/sw.js: passed. Global TS 6: isolated strict tsc check of contracts.ts, sse.ts and store.ts passed with --ignoreConfig. npm run typecheck and npm run build blocked by missing vite/client; existing food tests blocked by missing vite; offline npm install failed ENOTCACHED (@eslint/js). No browser, Playwright, Supabase, live SSE, offline replay, undo, or full regression validation performed. Full React typecheck remains unverified.
## Open issues / TODO for later phases
Blocking: B9 handoff declares live integration pending; observed main.py registers legacy routes only, standalone v3 app exists but production integration/auth must be verified. Review full typecheck, queue security/session lifecycle, multi-tab and expiry behavior, task reload and waiting-user resume, accessible undo, actual offline logging and legacy regression. Complete F1 acceptance before F2. Markdown export omits binary assets and possibly lockfile; apply overlay to original repo, not reconstructed snapshot.
## How to run / verify this phase
Apply overlay paths to feat/p2MC working tree, review diff. In frontend install dependencies using original lockfile, run npm run typecheck, npm run build, npm run test:unit and node --test tests/f1.test.mjs (Node 22.18+ or 24). Integrate v3 on same authenticated API before enabling VITE_RUNTIME_V3. Run npm run dev; test active task SSE refresh mid-task, reviewed log confirmation offline then online, duplicate retry, undo within ten seconds and expired undo, account switching, existing screens and npm run test:mobile. Do not treat this overlay as production-ready.
