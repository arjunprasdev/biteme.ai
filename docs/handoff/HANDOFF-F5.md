# HANDOFF-F5
## Summary (≤10 lines)
Voice Lounge (Aurora, light) on the B7 gateway `WS /api/voice/stream`, behind `VITE_RUNTIME_V3`. A floating 2D blob opens a full-screen lounge; the mic streams 16 kHz PCM from an AudioWorklet; captions stream live; replies play gaplessly from the binary TTS frames. Talking over the assistant (local VAD), tapping the mascot/Stop, Esc or typing stops audio at once on the device, then sends `barge_in`. Cards render beside the speech (reco list with highlightable items, draft, day summary…), `ui.navigate` moves the app and minimises the lounge, `ui.highlight` glows the item, undo is a chip (tap) or "undo" (voice), confirm cards have Yes/No. The mascot's states come only from real signals (mic level, step events, TTS amplitude). Language indicator + selector. Typed input always works; without the WS it falls back to `POST /api/assistant/turn`.
Not an acceptance sign-off — **no browser or device was used** (mobile Safari/Chrome untested), no live backend.

## Files added / changed (path — purpose)
- frontend/src/lib/voice/protocol.ts — pure: envelope parsing, lounge reducer, mascot state, navigate map, WS URL, languages.
- frontend/src/lib/voice/audio.ts — pure: WAV parser, PCM conversion, streaming 16 kHz downsampler, RMS/level, VAD.
- frontend/src/lib/voice/player.ts — TtsPlayer (gapless queue, instant stopAll, analyser level), shared AudioContext.
- frontend/src/lib/voice/mic.ts — MicCapture (AudioWorklet via Blob URL, ScriptProcessor fallback).
- frontend/src/lib/voice/useVoiceSession.ts — WS lifecycle, reconnect, barge-in, side effects, undo/confirm, HTTP fallback.
- frontend/src/components/voice/BlobMascot.tsx, VoiceCards.tsx, voice.css — mascot, cards, Aurora light styles.
- frontend/src/features/v3/VoiceLounge.tsx — launcher, lounge, minimised bar.
- frontend/tests/f5.test.mjs (12 tests), f5_player_harness.mjs + .sh (TtsPlayer with a fake AudioContext).
- scripts/apply_f5.py — mounts `<VoiceLounge />` after `<RuntimeFoundation />`, appends CONTRACTS §18.
- docs/contracts/F5.md, docs/handoff/HANDOFF-F5.md.

## Public interfaces (signatures, routes, event types, action names) — also merged into CONTRACTS.md
CONTRACTS §18. Uses WS /api/voice/stream (start, PCM, end_of_speech, barge_in, text, confirm, ping, stop; all §4.1 envelopes + voice.* events), POST /api/actions/{id}/undo, POST /api/assistant/turn (fallback), POST /api/tasks/{id}/resume|cancel (confirm in fallback), task SSE (F1).

## DB changes (migrations applied, new columns used)
None.

## Env vars added
Optional: `VITE_VOICE_WS_URL` (full WS URL). Otherwise the URL is built from `VITE_API_BASE_URL` / `VITE_API_URL` or the page origin — check which name your F1 client uses.

## Decisions made + reason
- Local stop before telling the server: gain → 0 and every scheduled source stopped in the same tick, late frames dropped, and a racing `tts.start` ignored until the server confirms (`tts.end{interrupted}`) or the next caption. Audio stops even if the network is slow.
- Barge-in VAD is stricter while TTS plays (RMS 1400, 4 frames ≈ 170 ms) because echo cancellation leaves some residue; normal speech uses the backend's VAD scale (500). Thresholds are constants in `Vad` — tune on devices.
- "Thinking" shows only after a real `step.started`/`tool.started` in the current turn (not on caption.final), per "progress binds only to real task events".
- Navigation via `history.pushState` + `popstate` so the lounge doesn't depend on being inside the router context.
- Lounge cards are compact (not F3 `RecoResults`) so speech + cards fit one screen and items can carry `data-voice-target`/`data-voice-rank` for `ui.highlight`. Every kcal shows provenance + sources.
- The undo chip is limited to min(server expires_at, 10 s) — the UI undo window in CONTRACTS §4.4.
- Text fallback reuses the same reducer for `/api/assistant/turn` task events, so typed and spoken turns render identically.

## Deviations from ARCHITECTURE-v3.1 (and why)
- `ui.highlight` targets are matched by `data-voice-target` (reco_item_id) or trailing rank number; the backend's exact `target_id` format wasn't visible in the code read — confirm live.
- Ack clips are played by the server (B7), so the client never fetches `/api/voice/acks/{clip_id}`.

## Tests: what ran, results (honest); what could not run
- `node --test frontend/tests/f5.test.mjs` → 12 passed (envelope parsing, full turn lifecycle → mascot states, step re-run replacement, barge-in state, card routing per turn + provisional replacement, undo window, confirm card, cancelled/STT-unavailable, navigate map, WS URL, WAV incl. streaming header, downsampler ratio, VAD playback thresholds).
- `tests/f5_player_harness.sh` (with a global tsc here) → "player harness OK": frames before tts.start dropped; WAV + headerless continuation scheduled gaplessly; stopAll stops all sources and drops later frames; raw linear16 plays.
- F3 (4) and F4 (9) tests still pass. Strict tsc over F3–F5 with shims (React, TanStack Query, F1 modules, `lib/supabase`) → 0 errors.
- `scripts/apply_f5.py` on a fixture: check → apply → second run "already applied".
- **Not run:** any browser, mobile Safari/Chrome, a real mic/speaker, real Bulbul audio format, live backend, `npm run typecheck/build`. Echo cancellation + barge-in behaviour, AudioWorklet from a Blob URL on iOS, and iOS audio routing (speaker vs earpiece with the mic open) are unverified.

## Open issues / TODO for later phases
- Device test matrix: iOS Safari (≥ 16), Android Chrome, desktop Chrome/Safari — mic permission, Worklet, first-tap audio unlock, barge-in latency, audio route. Record results here.
- Confirm the `tts.start` payload (does it carry `format`/`sample_rate`?) and whether each binary frame is a standalone WAV with `BITEME_TTS_CODEC=wav`; the player handles both, but raw linear16 without a header assumes 22050 Hz.
- Confirm `ui.highlight.target_id` format and `ui.navigate` screen names emitted by the router (`navigate` action).
- CSP: AudioWorklet via Blob URL needs `worker-src blob:` (or `script-src blob:`) if the PWA sets a CSP.
- Tune VAD thresholds on real devices; consider server `voice.trace` for latency display.
- The legacy v1 VoiceOverlay still exists; hide it once the lounge is accepted.

## How to run / verify this phase
1. F1–F4 applied. Extract this zip at the repo root; `python scripts/apply_f5.py --check`, then `python scripts/apply_f5.py`; review `git diff`.
2. `cd frontend && npm run typecheck && npm run build && node --test tests/f3.test.mjs tests/f4.test.mjs tests/f5.test.mjs && sh tests/f5_player_harness.sh`.
3. Flag on, backend B7 merged (ws_auth set), HTTPS: tap the blob → allow mic → "what should I eat for dinner" → captions stream, mascot thinks on step events, reply speaks and reco cards appear; talk over it → audio stops immediately; "the second one" → item glows; "log it" → "yes" → undo chip; "open Eat Out" → app goes to /scan and the lounge minimises. Deny the mic → text mode still answers.
