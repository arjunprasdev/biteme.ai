# HANDOFF-F3
## Summary (≤10 lines)
Progressive Home / Cook / Today on the v3 contracts, built on the F1+F2 overlay. Home reads cached `/api/home-picks` instantly and follows the precompute task in the background; Cook calls `recommend_meals` with an optional anchor dish; results show a context chip first, then server-ordered combos (anchor or Best #1 first) using F2's `MealComboCard`; skeletons are shaped like the cards; skeleton copy comes only from real `step.started` events. Today uses `get_day` and `delete_meal` (undo via the F1 toast). Everything sits behind `VITE_RUNTIME_V3`; with the flag off the app is unchanged.
Eat Out ranked results reuse `RecoResults` in F4 (they need the reviewed menu). Not an acceptance sign-off — not run in a browser or against a live backend.

## Files added / changed (path — purpose)
- frontend/src/lib/runtime/recoView.ts — `normalizeRecoList`, `contextParts`, `stepCopy`, `currentStep`.
- frontend/src/components/reco/RecoSkeleton.tsx — card-shaped skeleton.
- frontend/src/components/reco/RecoResults.tsx — context chip, staggered server-order reveal, reference ingredients, disclaimers, excluded.
- frontend/src/components/reco/reco.css — styles (reduced-motion aware).
- frontend/src/features/v3/HomePicksV3.tsx, CookV3.tsx, TodayV3.tsx — screens.
- frontend/src/features/v3/V3Route.tsx — flag gate around existing route elements.
- frontend/tests/f3.test.mjs — view-logic tests.
- scripts/apply_f3.py — wraps 3 route elements in App.tsx, appends CONTRACTS §16.
- docs/contracts/F3.md, docs/handoff/HANDOFF-F3.md.

## Public interfaces (signatures, routes, event types, action names) — also merged into CONTRACTS.md
CONTRACTS §16. Routes: GET /api/home-picks, GET /api/foods/{id}/reference (legacy), task routes (F1). Actions: recommend_meals, get_day, delete_meal. Events: step.started/step.finished (copy), task end events (refresh).

## DB changes (migrations applied, new columns used)
None.

## Env vars added
None (uses `VITE_RUNTIME_V3` from F1).

## Decisions made + reason
- Gate at the route (`V3Route` with `legacy` prop) instead of editing HomePage/CookPage/TodayPage: their internals weren't in scope to rewrite, and the legacy import stays used (no `noUnusedLocals` break).
- `recommend_meals` is a synchronous action, so Cook has no step events; its skeleton carries a static label only (no percentages, no fake steps).
- The stagger reveals cards already received, in server order; it is presentation, not progress. Disabled under reduced motion.
- Today "realtime" = TanStack invalidation from F1 events (undo, queue drain), focus refetch and a 60 s interval — not Supabase Realtime subscriptions.
- `normalizeRecoList` tolerates the possible `picks` shapes; the exact `home_picks_cache.picks` shape was not visible in the supplied code.

## Deviations from ARCHITECTURE-v3.1 (and why)
- Cook results arrive at once (sync action), not card-by-card from an SSE envelope; true streaming is available via `/api/assistant/turn` (F6).
- Eat Out progressive results deferred to F4 (depend on menu review).
- Choosing a combo (pick → follow-up) still uses the classic screens; F3 adds no `onChoose` because the `choose_dish` argument schema was not verified.
- Classic screens remain reachable (collapsed on Home/Cook, below on Today) until v3 parity is confirmed.

## Tests: what ran, results (honest); what could not run
- `node --test tests/f3.test.mjs` → 4 passed (one real bug found and fixed: `read_page_2` copy).
- Strict type-check of F3 files with shims for React, TanStack Query and the F1/F2 module signatures → 0 errors (not the project's real declarations).
- `scripts/apply_f3.py` on a fixture App.tsx: check → apply → second run "already applied"; refuses without F1+F2.
- Not run: `npm run typecheck/build`, browser, Playwright, live backend; "first content < 1 s" not measured.

## Open issues / TODO for later phases
- Measure first content on device (Home warm cache should be the fast path; B8 measured server time only).
- Confirm `home-picks` `picks` shape and `task_id` field on a live run; confirm `get_day` meal object fields (`id`, `items`, `kcal`).
- Backend merge still required before enabling the flag (see HANDOFF-F1).
- F4: plug `RecoResults` into the menu flow after `verify_menu` → `recommend_meals {context: "restaurant"}`.

## How to run / verify this phase
1. Apply F1+F2 first (`python scripts/apply_f1_f2.py`). Extract this zip at the repo root; `python scripts/apply_f3.py --check`, then `python scripts/apply_f3.py`; review `git diff`.
2. `cd frontend && npm run typecheck && npm run build && node --test tests/f1.test.mjs tests/f2.test.mjs tests/f3.test.mjs`.
3. Flag off: app unchanged (`npm run test:mobile`). Flag on (after backend merge): Home shows cached picks immediately; with an empty cache the skeleton shows real step copy and fills when the task settles; Cook "rajma chawal" → anchor card first; Today delete → meal disappears, Undo restores it.
