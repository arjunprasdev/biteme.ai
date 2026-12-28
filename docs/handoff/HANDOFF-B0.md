# HANDOFF-B0

## Summary (≤10 lines)
- Built the B0 Sarvam capability spike suite in `backend/spikes/` (8 spikes + `run_all`), one README command each.
- **Live measurements have NOT been taken yet.** The build machine's corporate gateway blocks `*.sarvam.ai`
  (HTTP 403 page, policy `SWG-Block-Any-Gen-AI-Unapproved`). Run `python -m spikes.run_all` from an allowed network
  and paste `spikes/out/FACTS.md` into the "Measured" column below (see § How to run).
- Every documented fact below comes from Sarvam's official SDKs (clients generated from the API definition):
  `sarvamai 0.1.54a1` and `sarvam-managed-agents 0.2.0`. `docs.sarvam.ai` was unreachable (same block).
- The suite was verified end-to-end against a local mock of the documented endpoints, and the Managed Agents spec was
  validated offline with the real SDK (`--dry-run`).
- Big findings: Clef is a decision API (`/v2/systemone`), not a chat model. Embeddings have **no endpoint in the SDK**,
  so the dimension is unknown until the spike runs. STT partials need `/speech-to-text-realtime/ws`. Bulbul v4
  streaming means `bulbul:v4-flash`. Doc AI is poll-only and merges multi-photo jobs. Managed Agents function tools run
  in **our** process.
- Drafted `docs/CONTRACTS.md` (25 intents, enum values from 006–008, provider contracts, agent-tool drafts).

## Files added / changed (path — purpose)
| Path | Purpose |
|---|---|
| `backend/spikes/README.md` | Setup + one command per spike; what each measures |
| `backend/spikes/requirements.txt` | Spike-only deps: `sarvam-managed-agents`, `truststore`, `pillow` |
| `backend/spikes/_common.py` | Config (key from env or backend settings, never printed), TLS (`SPIKE_TLS`), proxy-block detection, timing stats, `Report`/`Fact`, JSON-schema subset validator, CLI |
| `backend/spikes/_audio.py` | WAV↔PCM, resample, speech bounds, Bulbul test-speech synthesis |
| `backend/spikes/_menu.py` | Menu images + scoring vs ground truth (rapidfuzz) |
| `backend/spikes/chat.py` | 105B / 105B-conversations: models, context, TTFT, tokens/s, tool calls (parallel + round trip), json_schema, json_object |
| `backend/spikes/clef.py` | Clef + Prism 25-intent router eval, confidence gates, latency, image input → `clef_router` go/no-go |
| `backend/spikes/embeddings.py` | EmbeddingGemma 2 endpoint discovery, **dimension**, batch limit, latency, `dimensions` |
| `backend/spikes/tts_stream.py` | Bulbul WS first-audio per flush, codecs, per-sentence, REST stream, speakers, 11 languages, v4-pro access, REST field name |
| `backend/spikes/stt_stream.py` | Saaras v4 realtime partials, `vad.speech_end`, final latency after speech end, language detection; `/speech-to-text/ws` |
| `backend/spikes/docai.py` | Extract (menu schema, lifecycle, confidence, sources, idempotency, merged) + Classify + capabilities |
| `backend/spikes/gemma_menu.py` | `gemma4` image read vs Extract → `gemma_menu_fast_path` go/no-go |
| `backend/spikes/managed_agents.py` | Agent apply, streamed turn, in-process function tools, web_search allow-list, citations, session retention/delete, optional Custom API; `--dry-run` |
| `backend/spikes/agent_tool_server.py` | Local bearer-protected `/internal/agent-tools/{tool}` target for the Custom API check; logs requests |
| `backend/spikes/run_all.py` | Runs all spikes; writes `out/FACTS.md` + `out/summary.json`; stops on a network block |
| `backend/spikes/fixtures/make_menus.py` | 3 synthetic, photo-like menus + `expected.json` ground truth (Pillow) |
| `backend/spikes/data/intents.json` | The 25 intents + descriptions (Clef criteria; CONTRACTS §1) |
| `backend/spikes/data/router_eval.jsonl` | 80-utterance router eval (en 50 / Hinglish 25 / Hindi 5) for B4 |
| `backend/spikes/data/menu_extract_schema.json` | Doc AI Extract menu schema for B5 (`veg_flag` enum = 007's check) |
| `backend/tests/test_spikes.py` | Offline tests: intent list = contract, streamed tool-call reassembly, proxy-block abort + secret redaction, menu scoring |
| `backend/.gitignore` | `spikes/out/` ignored (raw API responses) |
| `docs/CONTRACTS.md` | Draft contracts (B1 finalises) |
| `docs/handoff/HANDOFF-B0.md` | This file |
| `README.md` | Pointer to the spikes, contracts and handoffs |

## Public interfaces (signatures, routes, event types, action names) — also merged into CONTRACTS.md
- **Intents (25):** recommend_home, recommend_eat_out, scan_menu, make_it_fit, compare, what_if, resolve_nutrition,
  explain_dish, draft_log, confirm_log, delete_meal, get_day, list_followups, answer_followup, dismiss_followup,
  recall, my_patterns, remember_preference, get_profile, update_goal, set_quiet_hours, navigate, open_camera, undo,
  smalltalk. Proposed tool, risk, v2 route and fast path for each are in CONTRACTS §1.
- **Data contracts reused later:** `spikes/data/intents.json` (B4), `router_eval.jsonl` (B4), `menu_extract_schema.json` (B5).
- **Agent-tool drafts (B6):** `lookup_indb(name, region)`, `map_ingredients(ingredients[{name, grams_raw}])`,
  `compute_nutrition(ingredients[{ingredient_id, grams_raw}], servings)`,
  `submit_food_record(dish, region, ingredients, sources[])`. No user identifiers anywhere (CONTRACTS §9).
- No app routes, events or actions were added in B0.

## Facts table
Status: **documented** = from the SDK's API definition (source column) · **⏳** = measured value pending the live run ·
**UNKNOWN** = not in any available source. SDK paths are relative to the `sarvamai` / `sarvam_managed_agents` package.

| # | Capability | Exact id / param | Documented value | Measured (`spikes/out/FACTS.md`) | Source |
|---|---|---|---|---|---|
| 1 | Chat endpoint | `POST https://api.sarvam.ai/v2/chat/completions`, header `api-subscription-key` | OpenAI-compatible. Models: sarvam-105b, sarvam-105b-conversations, gemma4, glm5.3(-flash), deepseekv4.1-flash-1017(-interactive), deepseekv4.1-flash-1214, deepseekv4-pro, kimi-k3.1-pro, qwen38-27b | ⏳ `GET /v2/models` list | `chat/client.py` (completions_v2), `types/v2model_ids.py` |
| 2 | Planning / critic model | `model: "sarvam-105b"` | 128K context; reasoning on by default, `reasoning_effort: null` turns it off (low/medium/high/max); default temp 1.0 (reasoning on) / 0.6 (off) | ⏳ context via `/v2/models/{id}`; TTFT; tokens/s | `chat/client.py` (completions) |
| 3 | Live voice/chat model | `model: "sarvam-105b-conversations"` | 32K context; reasoning always off; default temp 0.6 | ⏳ TTFT; tokens/s | `chat/client.py` (completions) |
| 4 | Tool calling | `tools`, `tool_choice` (auto, none, required, named), `parallel_tool_calls` | functions only; `parallel_tool_calls:false` = one call per turn; legacy `functions` rejected | ⏳ calls per turn with `true`; round trip | `chat/client.py` (completions_v2) |
| 5 | Structured output | `response_format` | `{type: json_schema, json_schema: {name, strict, schema}}` guarantees schema; `{type: json_object}` = valid JSON | ⏳ conformance, streamed | `chat/client.py` |
| 6 | Streaming | `stream: true`, `stream_options.include_usage` | SSE ending `[DONE]`; usage arrives in a final chunk with empty `choices` | ⏳ | `chat/client.py` (completions_v2) |
| 7 | Other chat params | `n`, `max_tokens`, `session_affinity`, `logprobs` | `n` = 1 only; `max_tokens` default 2048 incl. reasoning; `session_affinity` = opaque per-conversation id (prompt-cache routing, no PII); `logprobs` on sarvam-105b | — | `chat/client.py` (completions_v2) |
| 8 | Legacy chat | `POST /v1/chat/completions` | serves only the two sarvam-105b models | ⏳ status | `chat/client.py` (completions) |
| 9 | Router (Clef) | `POST /v2/systemone`, `model: "clef"` | `questions: {id: {type: choice, instructions, criteria: {option: description}}}`; 1–255 options; 65,536 tokens/request; deterministic; base64 `images` (URLs → 400); no streaming; `temperature` → 422; 60 s timeout | ⏳ top-1 accuracy, p50/p95 on 80 utterances | `decisions/client.py`, `types/system_one_*.py` |
| 10 | Router answer | `answers[id]` | `{choice, confidence, probabilities}`; `confidence = (p_top − 1/n)/(1 − 1/n)` (rescaled, not p_top) | ⏳ confidence gates 0.3/0.5/0.7 | `requests/system_one_choice_answer.py` |
| 11 | Router (Prism) | `model: "sarvam-prism"` | 2–255 options; 32,768 tokens per question; no images; top answer stable, probabilities vary slightly | ⏳ | `decisions/client.py` |
| 12 | Embeddings | endpoint + model id | **UNKNOWN.** No embeddings route in `sarvamai` 0.1.54a1. The spike tries `/v1/embeddings`, `/v2/embeddings` and `/embeddings` × catalogue ids containing `embed` + guesses | ⏳ endpoint, **dimension**, max batch, latency, `dimensions` | `spikes/embeddings.py` |
| 13 | Streaming STT (partials) | `wss://api.sarvam.ai/speech-to-text-realtime/ws` | `language_code` auto or 23 codes (Odia `or-IN`); `model` saaras:v4 (default); `stream_type` fast, balanced (default) or simulated (no partials); `mode` (final only) transcribe, translate, verbatim, translit or codemix; `endpointing` vad or manual; `encoding` linear16, linear32, mulaw or alaw (mono); `sample_rate` 8000 or 16000; `keyterms` ≤50; `prompt`; VAD tuning; `timestamp_granularity=word` | ⏳ first partial, VAD end delay, final latency after speech end, language + confidence | `speech_to_text_realtime_streaming/client.py` |
| 14 | STT realtime messages | client → server | `{"event":"audio_input","audio":b64}` (≤16,000 B per frame on fast) · `speech_start`/`speech_end`/`flush` (manual) · `config.update` · `end` · `ping` | — | `types/realtime_*.py` |
| 15 | STT realtime events | server → client | `session.begin` (config echo, `turn_detection`) · `vad.speech_start` · `transcript.partial` · `vad.speech_end` · `transcript.final` (`language` + `language_confidence` when auto) · `session.end` · `error` (`code`, `is_fatal`). No transcript confidence. Close codes 1003, 1008 (60 s idle), 1011, 4000 | ⏳ observed event set | `types/realtime_*.py` |
| 16 | Streaming STT (other) | `wss://api.sarvam.ai/speech-to-text/ws` | `language-code` (unknown = auto; Odia `od-IN`); `vad_signals` → `{type: events, data.signal_type: START_SPEECH, END_SPEECH}`; `{type: data, data: {transcript, language_code, language_probability, metrics}}`; `flush_signal`; `input_audio_codec` wav, pcm_s16le, pcm_l16 or pcm_raw | ⏳ | `speech_to_text_streaming/*`, `types/speech_to_text_*.py` |
| 17 | Streaming TTS | `wss://api.sarvam.ai/text-to-speech/ws?model=bulbul:v4-flash&send_completion_event=true` | Models bulbul:v4-flash or bulbul:v3 (default v3; **v4-pro not on WS**). Messages: `{"type":"config","data":{language_code, speaker, pace, pitch, loudness, temperature, speech_sample_rate (8000, 16000, 22050 or 24000), output_audio_codec (linear16, mulaw, alaw, opus, flac, aac, wav or mp3), output_audio_bitrate, min_buffer_size, max_chunk_length, dict_id}}` → `{"type":"text","data":{"text"}}` (≤2,500 chars) → `{"type":"flush"}`. Server sends `{"type":"audio","data":{audio, content_type}}` then `{"type":"event","data":{"event_type":"final"}}`. Idle close 60 s; `ping` | ⏳ first audio per flush (mp3, linear16, opus), per sentence | `text_to_speech_streaming/client.py`, `types/configure_connection_data.py` |
| 18 | TTS REST | `POST /text-to-speech`, `POST /text-to-speech/stream` | JSON base64 `audios`, default wav, ≤2,500 chars, ≤48 kHz · chunked raw audio, default mp3, ≤3,500 chars, ≤24 kHz | ⏳ first byte | `text_to_speech/client.py` |
| 19 | TTS voices | `speaker` | v4-flash: 200+ personas `<name>_<lang>_<style>`, default `shubh_enhi_ads`; v4-pro (limited access, REST only, ≤500 chars, emotion tags), default `shubh_en_narration_gentle`; v3: 37 names, default `shubh`. A wrong speaker returns 400 listing the valid ones | ⏳ catalogue; is `shubh_enhi_companion` (backend default) valid? | `text_to_speech/client.py` |
| 20 | TTS languages | `language_code` | bn, en, gu, hi, kn, ml, mr, **od**, pa, ta, te (`-IN`) | ⏳ all 11 | `types/text_to_speech_language.py` |
| 21 | TTS REST field name | `language_code` vs `target_language_code` | The SDK sends `language_code`; `app/providers/sarvam.py` sends `target_language_code` | ⏳ which one is accepted | `text_to_speech/raw_client.py` |
| 22 | Doc AI Extract | `POST /doc-ai/v1/job/extract` (multipart) | `file` (repeatable) or `upload_ids`; `schema` (JSON string, root object, depth ≤12, ≤1 MiB) or `config_id`; `instructions` ≤8,000 chars; `language` (default `indic`); `output_format` json, csv or xlsx; `mode` basic or advanced; model `sarvam-vision-v1` (only); `auto_orient`; `Idempotency-Key` header (changed request → 409) | ⏳ lifecycle timings, items, confidence; idempotent replay | `doc_ai/client.py` (extract) |
| 23 | Doc AI lifecycle | `GET /doc-ai/v1/job/{id}/status` → `/results` | **Poll only (no webhook in the API).** pending → running → completed, partially_completed, failed or rejected; results return 409 `RESULTS_NOT_READY` before a terminal state | ⏳ time to terminal | `doc_ai/client.py` (get_status, get_results) |
| 24 | Doc AI output | Extract results | `result` + `annotations` (mirrors result; each field has `confidence` + `sources`) + `source_map` + `usage`; **several files → one merged result** | ⏳ confidence distribution, source sample, merged behaviour | `doc_ai/client.py` |
| 25 | Doc AI Classify | `POST /doc-ai/v1/job/classify` | `file` (PDF, PNG, JPEG or TIFF; ≤10) + multipart `request` JSON `{config: {categories: [{type, description}]}, output: {include_evidence}}`; accepted → running → …; one label, `review_required`, confidence may be null | ⏳ menu vs app screenshot | `doc_ai/client.py` (classify) |
| 26 | Doc AI limits | `GET /doc-ai/v1/capabilities` | Split/Classify limits (`max_categories`, `max_source_pages`), `input_formats`, `retention_seconds`. **Extract per-job image/page cap: UNKNOWN** | ⏳ | `doc_ai/client.py` (get_capabilities) |
| 27 | Gemma 4 vision | `model: "gemma4"` on `/v2/chat/completions` | content parts `text` + `image_url` with inline `data:image/…;base64` only (remote URLs rejected); reasoning off unless `reasoning_effort` is set | ⏳ first item, total time, accuracy vs Extract | `chat/client.py` (completions_v2) |
| 28 | Managed Agents client | `pip install sarvam-managed-agents` (0.2.0, released 2026-12-23) | base `https://chat.sarvam.ai` (`SARVAM_MANAGED_AGENTS_BASE_URL`); `Authorization: Bearer <SARVAM_API_KEY>`; `sarvam.agents.apply(spec)`, `.run(spec, input, stream=True)`, `.delete(id)` | ⏳ apply latency, turn timings | `_sarvam_managed_agents.py`, `_helpers.py` |
| 29 | Agent definition | `AgentSpec(...)` | `name` slug `^[a-z0-9][a-z0-9-]{0,63}$`; **`model`** (field name confirmed); `model_settings` (temperature, top_p, max_output_tokens, tool_choice, reasoning); `limits` (max_turns, max_tool_calls_per_turn, max_tokens_per_turn); `function_timeout` 10–3000 s (default 600); `custom_apis`, `knowledge_bases`, `skills`, `webhooks`, `triggers`, `require_end_user` | **validated offline** (dry-run renders agent.json) | `_compose/agent.py` |
| 30 | Built-in tools | `tools=[WebSearchTool(filters={"allowed_domains": [...]}), todo(), schedules()]` | rendered `builtin_tools: {web_search: {allowed_domains}, sandbox: false, code_mode: false, todo: true, schedules: true, clarify: false, subagents: false}`, exactly as v3.1 §11.2; `allowed_domains` **or** `blocked_domains`, never empty | **validated offline**; ⏳ web_search use + citations live | `_compose/tools.py` |
| 31 | Custom tools (function) | `@function_tool` | Runs **in the process that runs the turn**: the hosted turn pauses, the runner calls our function and posts the result. ≤32 functions, parameters ≤16 KiB each, ≤64 KiB in total, results ≤64 KiB per post | **4 tools validated offline**; ⏳ live calls + order | `_compose/function_tool.py`, `_compose/function_calls.py` |
| 32 | Custom tools (HTTP) | `POST /v2/custom-apis` | `{name ≤256, description ≤200, host ≤253, auth, enabledForChats}`; auth `{type: bearer, token}`, `{type: basic, username, password}` or `{type: headers, headers[1–16]}`; bind with `AgentSpec(custom_apis=[…])` or `POST /v1/agents/{id}/custom-apis` | ⏳ how the agent calls it (tool name, request shape); needs a public tunnel | `_generated/models.py`, `_generated/resources.py` |
| 33 | Agent sessions | `/v1/conversations` | stream events TextDelta, ReasoningDelta, ToolCalled, ToolOutput, FunctionCallsRequested…; `DELETE /v1/conversations/{id}`; **retention: UNKNOWN** (no field in the spec) | ⏳ conversation fields | `_compose/events.py`, `_generated/resources.py` |
| 34 | Agent KB + schedules | `create_knowledge_base`, `upload_document`, `schedules` | exist in the SDK (v3.1 §11.4); not spiked in B0 | — | `__init__.py` exports |
| 35 | Voice identity | `POST /voices/clone`, `/voices/create` | voice cloning API exists (Content Studio is the UI); not spiked | — | `voice_cloning/client.py` |

## Decisions (go / no-go)
| Decision | Rule (coded in the spike) | Verdict |
|---|---|---|
| **Clef router** (`clef_router`) | top-1 ≥ 90 % **and** p50 ≤ 150 ms **and** p95 ≤ 300 ms on `router_eval.jsonl` (v3.1 §2.2 router budget < 150 ms) | **PENDING.** Run `python -m spikes.clef`. Until then B4 keeps heuristics first + 105B fallback. Clef fits the shape well (calibrated, deterministic, 255 options). |
| **Gemma menu fast path** (`gemma_menu_fast_path`) | median Gemma time-to-first-item ≤ 50 % of median Extract end-to-end time **and** median name recall ≥ 80 % | **PENDING.** Run `python -m spikes.docai` then `python -m spikes.gemma_menu`. Default is no-go (Extract only). |
| **Embedding dimension** | measured `len(embedding)` from the discovered endpoint | **UNKNOWN.** B1 must **not** create `009_embedding_index.sql` until this is known; `food_embeddings.embedding` stays untyped `vector`. |
| Spike location | — | `backend/spikes/` (reuses the backend venv, settings and `python -m` pattern of `scripts/`) |
| Credentials | — | Key from `SARVAM_API_KEY` or backend settings; redacted from every report |

## DB changes (migrations applied, new columns used)
None. Migrations 006–008 are still in `BiteMe-v3.1-build-pack/migrations/` (B1 adds them to `supabase/migrations/`).

## Env vars added
Spike-only; the API does not read them. They are not added to `backend/.env.example`, because that file is excluded
from the AI assistant by org content policy. Add them by hand if wanted.
- `SPIKE_TLS` = `auto` (default), `truststore`, `keychain` or `certifi`. Trust store for spike HTTPS/WSS; verification is never disabled.
- `SARVAM_WS_URL` (optional; default derived from `SARVAM_BASE_URL`).
- `SARVAM_MANAGED_AGENTS_BASE_URL` (the SDK's own variable; default `https://chat.sarvam.ai`).
- `SPIKE_AGENT_TOOL_TOKEN`: shared bearer for `agent_tool_server` and the Custom API check.
- Existing settings also read: `SARVAM_API_KEY`, `SARVAM_BASE_URL`, `SARVAM_TTS_SPEAKER`.

## Decisions made + reason
1. **Facts from SDK sources.** The docs site was blocked. The SDKs are generated from Sarvam's API definition, and every row cites the file.
2. **Realtime STT endpoint for B7.** `/speech-to-text-realtime/ws` is the one with partial captions (`stream_type=fast`) and VAD events.
3. **One Extract job per photo (B5).** Extract merges several files into one result, which would lose per-page provenance (`page_no`). This matches v3.1 §5.2 `extract_page[1..4]`.
4. **Function tools are the default B6 mechanism** (proposal; B6 decides). They need no public endpoint and no inbound auth, and they run our verifier in our process. Custom APIs remain the fallback; `agent_tool_server.py` mirrors that route shape for the spike.
5. **Synthetic menus with ground truth.** This lets Extract and Gemma be scored on name, price, kcal and veg flag without licensing third-party photos. Real photos via `--images` are still preferred.
6. **Router eval data lives with the spike** (`data/*.json[l]`) and is referenced from CONTRACTS §1, so B4 inherits one source of truth.

## Deviations from ARCHITECTURE-v3.1 (and why)
- §2.2 "Clef … router": Clef is a **decision API** (`/v2/systemone`, probabilities over our options), not a chat or completions model. The router calls it with one `choice` question (CONTRACTS §8).
- §6.1 "Bulbul v4 streaming TTS" means model id **`bulbul:v4-flash`**. `bulbul:v4-pro` is REST-only and limited access.
- §6.1 "Saaras v4 streaming STT": there are two sockets; use `/speech-to-text-realtime/ws` (partials, VAD events, `language_code=auto`).
- §11.3 `/internal/agent-tools/{tool}` may be unnecessary if B6 uses `@function_tool` (see Decisions §4).
- §12 "Document AI completion mechanism (poll vs webhook)": resolved as **poll** (no webhook in the API).
- Language codes: Odia is **`od-IN`** for TTS, `/speech-to-text/ws` and the current backend `TTS_LANGS`, but **`or-IN`** for realtime STT. B7 needs a mapping.
- No live measurements in B0 (network block); the measured column is pending.

## Tests: what ran, results (honest); what could not run
**Ran (all on the build machine, no Sarvam network):**
1. `python -m compileall -q spikes`: OK. Import check of all 14 spike modules: OK.
2. `ruff` is not installed (and package installs needed approval), so `ruff check` did not run. A stand-in AST check for unused imports found 1, which is fixed. Lines over 120 chars remain; E501 is not in `ruff.toml`'s selected rules, and existing code has long lines too.
3. `python -m pytest -q tests/test_spikes.py`: **4 passed**. Full suite `python -m pytest -q`: **48 passed, 1 skipped** (pre-existing skip).
4. `python -m spikes.managed_agents --dry-run` with the real `sarvam-managed-agents` 0.2.0 SDK, loaded from the downloaded wheel via `PYTHONPATH` (not installed): AgentSpec, built-ins and 4 function tools accepted; agent.json rendered (fact rows 29–31).
5. `python -m spikes.run_all --skip managed_agents --images <2 repo screenshots>` against a **local mock** of the documented HTTP + WebSocket endpoints, then `python -m spikes.clef --limit 3 --image …`. This exercised request building, SSE tool-call reassembly, WS pacing and VAD timing, Doc AI lifecycle and idempotency, scoring, both go/no-go rules, and FACTS.md generation. No errors. **Mock numbers are not facts**; the output was deleted.

**Could not run:**
- Every live Sarvam call. From this network `https://api.sarvam.ai` and `https://chat.sarvam.ai` return an HTML 403 from the corporate secure web gateway (policy `SWG-Block-Any-Gen-AI-Unapproved`).
- Synthetic menu generation (Pillow not installed).
- The Custom API path (needs a public tunnel).

## Open issues / TODO for later phases
- **Run the spikes** off the corporate network, fill the Measured column and the Decisions verdicts, and update CONTRACTS §8 status. This is a prerequisite for B1's `009` index and B4's router choice.
- **Network:** the app itself cannot reach Sarvam from this corporate network (same block). Python behind the TLS-inspecting proxy also needs `truststore` (or equivalent) in the app (B9 hardening).
- `app/providers/sarvam.py` TTS sends `target_language_code`; the current SDK uses `language_code` (fact 21 decides; fix in B7).
- The backend default speaker `shubh_enhi_companion` is not in the SDK's examples; fact 19 checks it (B7).
- `app/providers/sarvam.py` marks the Doc AI parse paths UNVERIFIED. The SDK confirms `/doc-ai/v1/job/parse`, `/status` and `/results` (B5 can drop the caveat).
- `sarvamai` 0.1.52 is installed in the backend venv but is neither in `requirements.txt` nor imported by app code.
- Router eval has 80 utterances; B4 should grow it (≥300, including real voice transcripts and multi-intent turns).
- Managed Agents session retention and hosting region are unknown (not in the API). Ask Sarvam before storing research sessions (DPA).
- The EmbeddingGemma 2 endpoint may need a name from Sarvam if discovery finds nothing (`--path/--model` flags exist).

## How to run / verify this phase
```bash
cd backend && source .venv/bin/activate
pip install -r requirements.txt -r spikes/requirements.txt
export SARVAM_API_KEY=...                         # or keep it in backend/.env
python -m spikes.run_all                          # ~10–15 min; writes spikes/out/FACTS.md + per-spike JSON
python -m spikes.run_all --images a.jpg b.jpg c.jpg   # optional: real menu photos for docai + gemma_menu
python -m pytest -q tests/test_spikes.py          # offline tests
python -m spikes.managed_agents --dry-run         # offline agent-spec validation
```
Then copy `spikes/out/FACTS.md` values into the "Measured" column above, set the three Decisions, and update the
CONTRACTS §8 status column. If you see `NetworkBlocked`, the network still blocks Sarvam.
