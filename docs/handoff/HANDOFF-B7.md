# HANDOFF-B7

## Summary (≤10 lines)
B7 adds the **Voice Lounge gateway** `WS /api/voice/stream`, again as an overlay on B6 (the v1 repo was not available here).
- Client streams PCM + control messages; server streams Saaras partial/final captions, runs each turn as a durable **`voice_turn` task** (same steps as B4 `assistant_turn`), and streams Bulbul audio **sentence by sentence** (`tts.start` → binary frames → `tts.end`) plus `card` / `ui.navigate` / `ui.highlight` events.
- **Instant ack:** short phrases pre-rendered per language in the session voice; played only if nothing is speaking after 300 ms.
- **Barge-in** (explicit or a new partial while speaking) cuts audio and the model stream; checkpointed task state is kept; the next turn works.
- **Referents** from `conversation_state.working` ("the second one", "log it", "make it half", "undo that") are deterministic — no model call, numbers recomputed by code.
- **Low confidence** → read-back + one question; low-confidence writes need "yes". Language detected (STT → script → `/text-lid`); replies and card text translated via Sarvam Translate; every language is spoken.
- All voice writes go through the Action Registry with `channel='voice'` (spoken confirmation + `undo` card; `confirm_write` waits for "yes").
- Tests: **234 passed** (206 earlier + 28 B7). Voice golden set **40/40** (text-injected, fake providers). **No live Saaras / Bulbul / Translate / LID call was made** — the p50 < 1.2 s acceptance is **not yet measured**.

## Files added / changed (path — purpose)
New
- `backend/app/api/v3/voice.py` — `WS /api/voice/stream` (query-token auth, close codes) and `GET /api/voice/acks/{clip_id}`.
- `backend/app/voice/session.py` — one connection: control messages, PCM → STT, server VAD, turn lifecycle, event forwarding, sentence TTS queue, ack timing, barge-in, `voice.trace`.
- `backend/app/voice/turns.py` — per-turn plan: language + gloss, confirm/clarify state, referents, router, confidence thresholds, `voice_turn` task start.
- `backend/app/voice/referents.py` — "second one" / "log it" / "make it half|double" / "undo that" from `working`; multilingual yes/no.
- `backend/app/voice/lang.py` — language normalisation and detection (STT code → script → LID).
- `backend/app/voice/speech.py` — `SentenceChunker` (Latin + Indic sentence ends, 240-char cap).
- `backend/app/voice/voices.py` — `speaker_for(language, voice_id)`; never silent (see Decisions).
- `backend/app/voice/acks.py` — `AckStore`: render, cache (memory + disk), `clip_id`.
- `backend/app/assistant/interrupt.py` — in-process interrupt marks checked by the orchestrator.
- `backend/app/tasks/voice_turn.py` — task kind `voice_turn` (resume key `confirmed`).
- `backend/app/providers/sarvam_stt.py` — Saaras realtime WS adapter + `normalize_event`.
- `backend/app/providers/sarvam_tts.py` — Bulbul streaming WS adapter.
- `backend/app/providers/sarvam_text.py` — Translate + Language ID (behind `resilience.guarded`).
- `backend/evals/voice.py`, `evals/voice_golden.json` (40 cases: 22 en, 6 hi, 6 ta, 6 kn), `evals/voice_support.py` (fake STT/TTS/translator/chat + WS client).
- Tests: `backend/tests/test_b7_voice.py` (9), `backend/tests/test_b7_offline.py` (19 incl. parametrised), `backend/tests/b7_support.py`.

Changed
- `app/assistant/orchestrator.py` — honours interrupts; passes `channel` to tools; logs `language/text_en/stt_confidence/channel` on the utterance; appends channel rules + English gloss to the prompt; merges router `working_patch` hints; `localize()` for template replies.
- `app/assistant/prompts.py` — `channel_rules()` (reply language, 1–2 spoken sentences), `voice_reply()` spoken wording for fast-path tools.
- `app/assistant/tools.py` — `ToolContext.channel` (`assistant` | `voice`) → `ActionExecutor` channel.
- `app/tasks/log_draft.py` — `parse_parts` strips spoken lead-ins / time tails (see Decisions 9). `tests/test_b3_offline.py` gained two cases.
- `app/providers/resilience.py` — `sarvam_lid` policy.
- `app/api/v3/runtime.py` — builds `stt`, `tts`, `translator`, `ack_store`; mounts the voice router.
- `app/domain/contracts.py` — `voice.ready|error|trace` event types, `VOICE_ONLY_EVENTS`, route `GET /api/voice/acks/{clip_id}`.
- `docs/CONTRACTS.md` (§4.1 rows, TTS provider row, §4.5 route, new **§11**), `docs/BUILD-PHASES.md` (B7 status), `backend/.env.example.b0-additions` (B7 block).
- `phases/*.md` — context-pack Bulbul note corrected (B2–B9, F1–F7): any v4 persona speaks any language; ml/od have v4 voices. `phases/PHASE-B7.md` restored to the B6-overlay version (an older copy had been attached).

## Public interfaces (merged into CONTRACTS.md §4.1, §4.5, §11)
- `WS /api/voice/stream?access_token=<jwt>` — protocol in §11.1. Close `4401` unauthenticated, `4503` runtime not ready.
- `GET /api/voice/acks/{clip_id}` — rendered ack audio (auth; 404 if not rendered).
- Events: `voice.ready`, `voice.error`, `voice.trace` (new, voice-only, `seq: null`); existing `caption.*`, `tts.*`, `barge_in`, `ui.*` now emitted.
- Task kind `voice_turn` (already in `TaskKind`); input `{text, text_en?, language, channel:'voice', conversation_id, route, stt_confidence?, confirmed?}`.
- `speaker_for(language, voice_id) -> (model, speaker)`; `AckStore.warm/get/planned`; `SarvamRealtimeSTT.open`, `SarvamStreamingTTS.stream`, `SarvamText.translate/identify`; `interrupt(task_id)`.

## DB changes
None. No migration. Uses existing `ai_tasks`/`ai_task_events` (kind `voice_turn`), `action_log.channel='voice'`, `meal_logs.source='voice'`, `conversation_state` (channel `voice`, `working.last_reco/chosen/pending_clarify`), `interaction_log` kinds `utterance`, `barge_in`, `voice_trace`.

## Env vars added
`SARVAM_WS_BASE`, `BITEME_STT_ENDPOINTING`, `BITEME_STT_SILENCE_MS`, `BITEME_TTS_CODEC`, `BITEME_TTS_SPEAKERS`, `BITEME_VOICE_ACK_AFTER_MS`, `BITEME_VOICE_ACK_DIR`, `BITEME_VOICE_POLL_MS`, `BITEME_VOICE_VAD_RMS`, `BITEME_VOICE_AUTO_BARGE_IN`, `BITEME_VOICE_MAX_TURN_SECONDS`, `BITEME_VOICE_MIN_STT_CONF`, `BITEME_VOICE_WRITE_STT_CONF`, `BITEME_VOICE_MIN_ROUTE_CONF` — defaults in `.env.example.b0-additions`.

## Decisions made + reason
1. **Turn runs inline in the API process** (task row first, then `run_inline`) so barge-in can stop the model stream in-process with low latency. Durability is unchanged: a crash leaves a normal task a worker can finish (just not interruptible; speech is still cut at the gateway).
2. **Voice-only events are not stored** (`seq: null`); stored task events keep their `seq`, so SSE replay of a voice turn still works.
3. **Every language is spoken.** Sarvam docs (read in B7) say the language tag in a v4 persona ID is not a restriction. Order: profile voice if its tag matches → configured native persona → profile voice → `simran_en_customer`. B6-era behaviour left Tamil/Kannada silent (12/40 golden cases had no audio and were silently excluded from latency); fixed.
4. **No guessed persona IDs.** Built-in: en/hi (live in B0), ml/od (`sreejith_ml_customer`, `ipsita_or_customer`, from the 23 Dec 2026 changelog — not live-tested). Tamil/Kannada/Telugu native voices must be chosen on the Voices page and set in `BITEME_TTS_SPEAKERS`.
5. **Ack after 300 ms, not immediately** — fast-path turns answer sooner than an ack would finish; acks only fill real waits. Rendered once per session language + English.
6. **Translation:** routing uses an English gloss; dish names stay as said; card `reasons/headline/tweaks` translated, `original_text` kept; numbers stay tool-computed digits.
7. **Referents are deterministic** (regex over the gloss + `working`) — predictable, testable, no invented numbers.
8. **Confidence:** STT < 0.6 → read back, nothing runs; a write with STT < 0.8 → read back, runs after "yes"; Decisions-API route < 0.6 → read back.
9. **Fixed `log_draft.parse_parts` (B3 code) although out of scope**, because it blocked B7 acceptance: the B4 router passes whole "I had 2 chapati and dal for dinner" sentences, so items were named "I had 2 chapati" and "make it half" scaled an unknown dish instead of 2 → 1 chapati. The golden set now checks exact draft item names.
10. **Eval is strict about audio:** a spoken reply without first audio is a failure; `audio_coverage` reported.

## Deviations from ARCHITECTURE-v3.1 (and why)
- **Opus input not accepted** — PCM s16le 8/16 kHz only (no Opus decoder in the stack; Saaras realtime takes linear16). The frontend must capture PCM (AudioWorklet).
- **Barge-in interrupt is in-process**, not a DB flag (see Decision 1). B9 can move it to LISTEN/NOTIFY for multi-process workers.
- **`bulbul:v3` is not used** for Malayalam/Odia — v4-flash now has those voices (docs).
- **Signature voice from Content Studio** is used only if its ID works as a `speaker` value; not verified.

## Tests: what ran, results (honest); what could not run
Environment as B6 (Python 3.12.16, PostgreSQL 16.2 + pgvector 0.6.2, Supabase shim).
- `pytest backend/tests` → **234 passed** (206 earlier + 28 B7); same with `-p no:randomly`.
- `python -m scripts.verify_migrations --with-shim --v1-dir tests/db/v1_baseline` on a fresh DB → OK (001→011 twice).
- `pytest backend/spikes/test_offline.py` → 7 passed.
- Acceptance (`test_b7_voice.py`; real WebSocket via TestClient, real DB and Action Registry, fake STT/TTS/translator/chat):
  - **Recommend → choose → log → undo fully by voice:** reco card (not a log) → "the second one" chooses item #2 with `ui.highlight` → "log it" drafts → "yes" confirms (`meal_logs.source='voice'`, `action_log.channel='voice'`, spoken confirmation + `undo` card) → "undo that" soft-deletes the meal.
  - Explicit barge-in and automatic barge-in (new partial while speaking): `tts.end{interrupted:true}`, model stream stopped, interrupted task persisted, next turn works, trace note `barge_in:auto`.
  - Low STT confidence → read-back + one question, nothing written; Hindi + Tamil turns route via the English gloss, reply translated, card text translated with dish names untouched, **Tamil now spoken**; `confirm_write` runs once after "yes" and not after "no"; "make it half" → items `chapati`, `dal`, kcal ratio 0.5, chapati portion 1 piece; slow turn plays the pre-rendered ack and the clip route serves it; no token → 4401; no STT → typed turns still work.
- Offline (`test_b7_offline.py`): language detection, referents, multilingual yes/no, sentence chunking, voice selection (incl. never-silent fallback and native override), spoken wording, STT event normalisation, Translate/LID request shapes (mocked HTTP), STT/TTS adapters against a **local fake** Sarvam WebSocket server, ack caching.
- Voice golden set `python -m evals.voice` → **40/40**; intent, language and localised-reply rate 1.0; **audio coverage 40/40**; final→first audio p50 **124 ms**, p95 **313 ms** (latest run; runs vary ~110–130 / 180–330 ms). These are **pipeline numbers with fake providers** — they exclude Saaras finalisation, Bulbul synthesis and network time.
- **Not run:** any live Saaras, Bulbul, Translate or LID call (no key here); end-of-speech → first audio on real audio (**the B7 acceptance number is not measured**); recorded-audio golden set; translation quality (the fake translator only prefixes the language); a browser client. Unverified live: Saaras event names and whether finals carry `confidence`, the manual `flush` message, Bulbul config field names and completion event, `/text-lid` response fields, whether a Content Studio voice ID is accepted as `speaker`.

## Open issues / TODO for later phases
- **Measure acceptance live:** with `SARVAM_API_KEY`, run a session with recorded 16 kHz PCM per language and read `speech_end_to_first_audio_ms` from `voice.trace` (target p50 < 1.2 s). Record results here.
- **STT confidence may be absent:** `normalize_event` reads `confidence` only if Saaras sends it. If not, the STT read-back never triggers (only empty-text and router-confidence checks remain). Verify live; if absent, consider a proxy (e.g. very short/odd transcripts before writes).
- **Native Tamil/Kannada/Telugu voices:** pick personas on the Voices page and set `BITEME_TTS_SPEAKERS`; until then they speak in the user's/default persona.
- **Golden set:** Indic utterances are hand-written — native-speaker review needed; add recorded-audio cases.
- **`undo {}` scope (B3):** undoes the user's newest undoable action within the DB window (30 s), across conversations — acceptable, but a voice "undo that" right after switching screens may undo a UI action. Revisit with B8 context.
- **B4 template grammar:** `explain_dish` says "a indian biryani" (article before vowels). Not fixed (out of scope).
- **Synthetic catalog realism (B4):** one home reco offered Margherita pizza as option #2 for a South-Indian profile; a catalog/ranking issue, not voice.
- **MERGE (required):** set `services["ws_auth"]` to v1's Supabase JWT verifier; mount under the same origin as the PWA.
- **Frontend (F-phase):** capture PCM via AudioWorklet (16 kHz mono s16le), play binary frames between `tts.start`/`tts.end`, send `barge_in` on local VAD while playing, render `caption.*`, cards, `ui.highlight`, the `undo` card and the `confirm` card (`{"type":"confirm"}`).

## How to run / verify this phase
```bash
cd backend
export BITEME_TEST_DSN=postgresql://…/throwaway BITEME_TEST_SHIM=1 BITEME_VOICE_ACK_DIR=/tmp/acks
python -m pytest -q tests                                   # 234 expected
python -m pytest -q tests/test_b7_voice.py tests/test_b7_offline.py
python -m evals.voice --dsn "$BITEME_TEST_DSN" --verbose    # 40 cases, offline fakes, records eval_runs
python -m scripts.verify_migrations --dsn "$FRESH_DB" --with-shim --v1-dir tests/db/v1_baseline
# live (needs SARVAM_API_KEY; not run in B7):
#   uvicorn --factory app.api.v3.standalone:create_app  (or v1 app + install_v3)  → connect ws://…/api/voice/stream?access_token=<jwt>
#   send {"type":"start","language":"auto","sample_rate":16000}, stream 16 kHz PCM, then {"type":"end_of_speech"}
#   read voice.trace.speech_end_to_first_audio_ms per turn; repeat for en/hi/ta/kn
```
