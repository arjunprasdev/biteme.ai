# HANDOFF-F4
## Summary (≤10 lines)
Eat Out menu scan on the v3 runtime, behind `VITE_RUNTIME_V3`. The user adds up to 6 page photos (camera or gallery); each is uploaded to the private `menu-images` bucket under their user id, then `start_menu_review` receives the storage paths. Page tiles show Uploading / Queued / Reading / Read / Couldn't read / Not a menu, driven only by real task events and the B5 `menu_items_review` card. Dishes appear page by page; once the task waits for review, low-confidence fields are highlighted and fixed with one tap. Edits go to IndexedDB immediately and to the server draft (`verify_menu {draft:true}`) after 1.5 s, so they survive reload. A failed page can be retried (same or new photo) while other pages continue. "Show my combos" sends `verify_menu` and shows ranked combos with F3 `RecoResults`, with optional re-rank by a named dish.
Not an acceptance sign-off — not run in a browser, against the real project build, Supabase Storage or a live backend.

## Files added / changed (path — purpose)
- frontend/src/lib/runtime/menuView.ts — pure logic: review card, phase, page tiles, retry merge, edits, step copy.
- frontend/src/lib/runtime/menuUpload.ts — image checks + Supabase Storage upload (`menu-images`, `<uid>/scans/<key>/…`).
- frontend/src/lib/runtime/menuSession.ts — IndexedDB session (task, scan, local edits, retry state).
- frontend/src/components/menu/MenuPageTiles.tsx, MenuReviewList.tsx, menu.css — tiles and review list.
- frontend/src/features/v3/MenuScanV3.tsx — the screen.
- frontend/src/features/v3/V3Route.tsx — **replaces the F3 file**; adds `screen="scan"` (home/cook/today unchanged).
- frontend/tests/f4.test.mjs — 9 tests on menuView.
- scripts/apply_f4.py — wraps the `/scan` route, appends CONTRACTS §17, checks the Supabase client export.
- docs/contracts/F4.md, docs/handoff/HANDOFF-F4.md.

## Public interfaces (signatures, routes, event types, action names) — also merged into CONTRACTS.md
CONTRACTS §17. Actions: start_menu_review, verify_menu (draft true/false), recommend_meals (context restaurant, constraints.scan_id, anchor?). Routes: task SSE (F1), POST /api/tasks/{id}/cancel. Events: step.started/finished/failed, card (menu_items_review, reco_list), waiting_user, task.finished, task.failed. Storage: bucket menu-images.

## DB changes (migrations applied, new columns used)
None. (A page retry creates one extra menu_scans row + ai_task, then cancels the task.)

## Env vars added
`VITE_MENU_BUCKET` (optional, default `menu-images`). Not added to .env.example because the default matches ARCHITECTURE §12 / CONTRACTS §9.4.

## Decisions made + reason
- Client uploads straight to Storage, then passes paths: start_menu_review accepts storage paths only, and ARCHITECTURE §1.2 lets the frontend use the anon key for Storage upload. Path prefix `<user_id>/` matches the backend's default path-ownership check.
- Per-page retry = a one-page helper `menu_review` whose items replace that page. The backend has no retry-page action, and a failed optional step is not re-run on resume (CONTRACTS §7.1). This needs no backend change; the trade-off is an extra scan row per retry.
- Retry is allowed while other pages are still being read. Retried items are held separately until the server list exists, so later pages still stream in.
- Local edits win over the server card on reload (they are always at least as new); the server draft covers another device or cleared storage.
- Ranked combos: a reco_list card event is used if the task emits one; otherwise recommend_meals on the finished scan (documented in CONTRACTS §8.4). menu_review's own result card isn't read because the F1 task summary shape for `result` was not confirmed.
- Only fields present on an item (plus flagged ones) are editable — the frontend never adds fields the backend didn't send. `veg_flag` uses the VegFlag vocabulary.
- Limits: 6 pages and 8 MB from ARCHITECTURE §3.3 / CONTRACTS §9.4; no client-side resize (v1 `lib/image.ts` API not checked).

## Deviations from ARCHITECTURE-v3.1 (and why)
- Retry is not a step re-run inside the same task (not supported by the runner); see decisions.
- Classic ScanPage stays reachable (collapsed) until v3 parity is confirmed.

## Tests: what ran, results (honest); what could not run
- `node --test frontend/tests/f4.test.mjs` → 9 passed (B5 card sequence with a failed page, card/local precedence, draft-saved card wins, phase after verify, retry merge, edit validation, no invented fields, verify payload cap, step copy).
- `node --test tests/f3.test.mjs` → 4 passed (F3 unchanged).
- Strict tsc (noUnusedLocals/Parameters) over F3+F4 files with shims for React, TanStack Query, the F1 modules and `lib/supabase` → 0 errors. Real React/Supabase type declarations were not available here.
- `scripts/apply_f4.py` on a fixture: check → apply → second run "already applied"; refuses without F3; refuses when lib/supabase.ts has no `supabase` export.
- Not run: `npm run typecheck/build`, browser/Playwright, real Storage upload, live backend, reload test in a browser.

## Open issues / TODO for later phases
- Confirm `lib/supabase.ts` exports `supabase` and whether it can be null (code handles both).
- Confirm Storage RLS allows the user to insert into `menu-images/<uid>/…`, and that `validate_upload_path` accepts `<uid>/scans/<key>/p<n>.<ext>` (HANDOFF-B3/B5 merge item).
- Confirm the exact `MenuItemReview` field names for price/kcal (`price`, `declared_kcal` assumed for labels; unknown names still work as generic fields).
- Confirm F1 `useTaskStream.reconnect()` resumes after the SSE stream ends on waiting_user (used after verify).
- HEIC photos are rejected (JPEG/PNG/WebP only) — add client conversion/resize if needed.
- Choosing a combo (choose_dish) still uses the classic flow.

## How to run / verify this phase
1. F1+F2 and F3 applied. Extract this zip at the repo root (V3Route.tsx is replaced). `python scripts/apply_f4.py --check`, then `python scripts/apply_f4.py`; review `git diff`.
2. `cd frontend && npm run typecheck && npm run build && node --test tests/f1.test.mjs tests/f2.test.mjs tests/f3.test.mjs tests/f4.test.mjs`.
3. Flag on, backend merged: /scan → add 3 photos (one blurry) → tiles go Reading → Read; the bad page shows Couldn't read + Retry while others finish. Fix a highlighted price, reload the page → the edit is still there. Retry the bad page with a new photo → its dishes appear. Show my combos → ranked combos; type a dish on the menu → it comes first.
