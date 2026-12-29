# HANDOFF-F6

## Summary (≤10 lines)
F6 adds the personal surfaces and a text assistant on top of F1–F5, behind `VITE_RUNTIME_V3`:
- **Ask BiteMe** text panel (launcher above the Voice Lounge blob) on `POST /api/assistant/turn` + task SSE, rendered with F5's reducer and cards: ack, streamed text, cards, undo chips, Yes/No confirm, `ui.navigate`.
- **/you** screen: "What BiteMe remembers" (add · edit · forget with undo; notes marked "not used for suggestions"), **Habit Garden patterns** (evidence count, "Not me" / "That's me"), **location consent** (GPS · network only · none, city line with its source, home city, undo) and the **voice picker**.
- Voice choice is sent as `voice_id` in the F5 `start` frame (patched by the apply script); an open lounge switches from the next reply.
- No backend or wire change. Built against the B4/B7/B8 source in the uploaded repo export; **not run against a live backend or in a browser.**

## Files added / changed (path — purpose)
- frontend/src/lib/personal/memoryView.ts — pure: fact normalising/grouping, labels, evidence copy, undo-card parsing
- frontend/src/lib/personal/locationView.ts — pure: consent options/copy, PUT body (rounded coords, allowed keys), place line
- frontend/src/lib/personal/voicePrefs.ts — voice catalogue (documented IDs only), device storage, change event
- frontend/src/lib/personal/api.ts — memory / location / undo calls via F1 `requestJson`, browser GPS helpers
- frontend/src/lib/assistant/chat.ts — pure: seq dedupe, request body, error copy, cache keys to refresh
- frontend/src/lib/assistant/useAssistant.ts — text-turn hook (F1 useTaskStream + F5 reduceLounge)
- frontend/src/components/personal/{MemoryPanel, GardenPatterns, LocationPanel, VoicePicker, UndoChips, LocationBoot}.tsx, personal.css
- frontend/src/features/v3/AssistantPanel.tsx — launcher + panel (+ LocationBoot); PersonalV3.tsx — the /you page
- frontend/tests/f6.test.mjs — 9 Node tests
- scripts/apply_f6.py — idempotent wiring; docs/contracts/F6.md — merged into CONTRACTS.md as §19
- Changed by the script: frontend/src/App.tsx, frontend/src/lib/voice/useVoiceSession.ts (F5), docs/CONTRACTS.md, frontend/.env.example (if present)

## Public interfaces (signatures, routes, event types, action names) — also merged into CONTRACTS.md
CONTRACTS §19. Routes used: `POST /api/assistant/turn`, `GET /api/tasks/{id}/events` (F1), `POST /api/tasks/{id}/resume|cancel`, `GET /api/memory?include=all`, `PUT|DELETE /api/memory/{id}`, `POST /api/actions/remember_preference`, `POST /api/actions/{id}/undo`, `PUT /api/me/location`, `GET /api/me` (v1, read only), WS `start.voice_id` (B7). Client route `/you`. Components: `AssistantPanel`, `PersonalV3`, `GardenPatterns` (embeddable), `MemoryPanel`, `LocationPanel`, `VoicePicker`. Window event `biteme:voice-changed`. Storage: `localStorage biteme.voice_id`, `biteme.location_consent`; `sessionStorage biteme.assistant.conversation`, `biteme.assistant.language`, `biteme.location_refreshed`.

## DB changes
None.

## Env vars added
`VITE_SIGNATURE_VOICE_ID`, `VITE_SIGNATURE_VOICE_LABEL` (optional; empty = signature voice not listed).

## Decisions made + reason
- **Reuse F5's reducer and cards for text.** Text and voice turns carry the same §4.1 envelopes, so one reducer gives identical cards, undo and confirm behaviour.
- **Dedupe events by (task_id, seq).** Resuming after a confirm reconnects the stream; dedupe prevents doubled text whatever the reconnect replays.
- **GPS consent is saved only after the browser returns a position**, so a denied permission never leaves "GPS" stored. Coordinates are rounded to 2 decimals on the device (the server stores the same rounding).
- **App-open refresh only for users who opted in on this device**, once per tab session, never prompting for permission (`LocationBoot`).
- **Voice IDs only from the backend's documented list** (`app/voice/voices.py`); the Content Studio voice comes from env, not guessed. Malayalam/Odia voices are labelled "not yet tested by us" (B7 marked them docs-only).
- **Accept/reject = server statuses.** The backend has `active` / `rejected` only; "That's me" restores a rejected pattern, active patterns are shown as accepted. No extra "confirmed" state was invented.
- **Every memory/location write invalidates `["v3","home-picks"]`** (the server already expires the cache), so Home refetches and the next recommendation reflects the change.

## Deviations from ARCHITECTURE-v3.1 (and why)
- **Voice choice is a device setting, not a profile field.** No backend route writes `profiles.voice_id` (v1 `ProfileIn` has no such field). The WS `start.voice_id` overrides the profile value, so the choice works now but does not follow the user to another device.
- **No voice preview.** There is no preview endpoint; ack clips (`GET /api/voice/acks/{clip_id}`) only exist after a session warms that voice. The picker says "Open the Voice Lounge to hear it".

## Tests: what ran, results (honest); what could not run
- `node --test frontend/tests/f6.test.mjs` → **9 passed** (fact shapes as `_fact_out`, grouping, labels/evidence, undo card top-level and nested + 10 s cap, location body keys/rounding, place line and consent precedence, voice catalogue/storage guards, seq dedupe across replay, turn body/429 copy/cache keys).
- F5's `node --test frontend/tests/f5.test.mjs` → 12 passed (protocol unchanged by F6).
- `tsc --strict` over F3–F6 sources + the patched `useVoiceSession.ts` with local shims for F1/F2 modules, React and TanStack → 0 errors. The shims type JSX loosely (any intrinsic props), so attribute typos would not be caught.
- `apply_f6.py` on a fixture (F5-applied App.tsx, F5 useVoiceSession.ts, CONTRACTS.md, .env.example): `--check` → apply → re-apply (no change) → `--check` (no change); on an F4-only App.tsx it stops and writes nothing.
- **Not run:** real `npm run build`/`tsc` in your checkout, a browser, a phone, a live backend, real GPS, the WS voice switch.

## Open issues / TODO for later phases
- **Backend:** add `voice_id` to the profile write path (e.g. `PUT /api/me/profile` or an action) so the voice follows the account; then F6 can write it alongside the device copy.
- **Confirm field names:** `GET /api/me` → `profile.location_consent` / `home_city` (read defensively; if absent the device copy is shown); the `location` object from `location.refresh` (read as city/state/country/region_key/source — fields missing are simply not shown).
- **Assistant cards:** `VoiceCards` covers reco_list, reco_item, log_draft, day_summary, source_chip, followup, menu_items_review. A drafted log in the text panel has no Save button — say "save it" (or confirm in Today). Add card actions in F7 if wanted.
- **Navigation link:** add a "You" link to /you in your nav bar (the nav component was not in the export); the assistant's empty state links there meanwhile.
- `ui.navigate` screens `garden`, `history`, `voice` have no F5 mapping and are ignored (unchanged from F5).

## How to run / verify this phase
```
unzip BiteMe-F6-personal.zip -d <repo-root>
cd <repo-root> && python scripts/apply_f6.py --check && python scripts/apply_f6.py
cd frontend && node --test tests/f6.test.mjs && npx tsc --noEmit && npm run build
```
Manual (flag on, B8 merged): open /you → add "I don't eat paneer" → undo chip → Home/Cook combos have no paneer → edit it to "I don't eat mushrooms" → paneer can return → Forget → Undo restores. Choose "Use my phone's location" → allow → "BiteMe is using Bengaluru, KA from your phone's location"; reload → the choice is still selected (server value). Patterns: "Not me" → struck through; "That's me" → back. Voice: pick Aparna, open the Voice Lounge → next reply uses that voice. "Ask" → "what should I eat for dinner" → ack, text and combos; "I'm allergic to peanuts" → undo chip, and /you lists it.
