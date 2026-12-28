# BiteMe.ai — Phase B0 Sarvam capability spikes

Measure, don't assume: each script calls the live Sarvam APIs with your key and records **facts**
(capability · exact id/param · value · source · status) in `spikes/out/<spike>.json`. `run_all` merges them into
`spikes/out/FACTS.md` — paste that table into `docs/handoff/HANDOFF-B0.md` (§ Facts, "Measured" column) and copy
the go/no-go verdicts into § Decisions.

## Setup (once)
```bash
cd backend
source .venv/bin/activate
pip install -r requirements.txt -r spikes/requirements.txt   # + sarvam-managed-agents, truststore, pillow
export SARVAM_API_KEY=...        # or keep it in backend/.env (read the same way as scripts/smoke_test.py)
```
Network: `*.sarvam.ai` must be reachable. Behind a TLS-inspecting corporate proxy, `truststore` (installed above)
makes Python trust the OS certificate store; if the proxy *blocks* Sarvam you will get
`NetworkBlocked: HTTP 403 HTML page from a network proxy … (policy: …)` — run from another network.

## Run
```bash
python -m spikes.run_all                                # everything (~10–15 min, a few hundred API calls)
python -m spikes.run_all --only chat,clef               # subset
python -m spikes.run_all --images ~/menus/a.jpg ~/menus/b.jpg ~/menus/c.jpg   # real menu photos
```

| Spike | Command | Measures |
|---|---|---|
| Chat | `python -m spikes.chat [--runs 3]` | `/v2/models`, context window, TTFT, tokens/s, tool calling (parallel + round trip), `json_schema` / `json_object` on `sarvam-105b` and `sarvam-105b-conversations` |
| Clef router | `python -m spikes.clef [--image menu.jpg]` | 25-intent accuracy on `data/router_eval.jsonl`, confidence gates, latency for `clef` and `sarvam-prism` → **clef_router go/no-go** |
| Embeddings | `python -m spikes.embeddings [--path … --model …]` | finds the EmbeddingGemma 2 endpoint, **dimension**, max batch, latency, `dimensions` support |
| TTS | `python -m spikes.tts_stream [--speaker …]` | Bulbul WS first-audio per flush (mp3 / linear16 / opus), sentence streaming, REST stream, speakers, 11 languages, v4-pro access, REST field name |
| STT | `python -m spikes.stt_stream [--audio clip.wav]` | Saaras v4 realtime partials, `vad.speech_end`, final latency after speech end, language detection; `/speech-to-text/ws` |
| Document AI | `python -m spikes.docai [--images …] [--mode advanced]` | Extract with `data/menu_extract_schema.json`: lifecycle, confidence, sources, idempotency, merged multi-photo; Classify; `/capabilities` |
| Gemma menu | `python -m spikes.gemma_menu` (after docai) | `gemma4` image read time-to-first-item vs Extract → **gemma_menu_fast_path go/no-go** |
| Managed Agents | `python -m spikes.managed_agents [--keep]` | agent apply, streamed research turn, in-process function tools, `web_search` allow-list, citations, session retention; deletes what it creates |
| Managed Agents (offline) | `python -m spikes.managed_agents --dry-run` | validates the agent spec + tool schemas locally (no key, no network) |

Synthetic menu photos (with ground truth in `out/menus/expected.json`) are drawn on first use; regenerate with
`python -m spikes.fixtures.make_menus`. Real photos are better evidence — pass them with `--images`.

### Optional: Custom API (hosted agent → our HTTP endpoint)
```bash
export SPIKE_AGENT_TOOL_TOKEN=$(python -c "import secrets; print(secrets.token_urlsafe(24))")
python -m spikes.agent_tool_server &                    # http://127.0.0.1:8787/internal/agent-tools/{tool}
ngrok http 8787                                         # or: npx cloudflared tunnel --url http://localhost:8787
python -m spikes.managed_agents --custom-api-host <public-host> --custom-api-token "$SPIKE_AGENT_TOOL_TOKEN"
```
Requests the hosted agent sends are logged to `out/agent_tool_server.jsonl` (method, path, header names, body).

## Data files reused by later phases
- `data/intents.json` — the 25 router intents (CONTRACTS draft; B4 router).
- `data/router_eval.jsonl` — router eval set (en / Hinglish / Hindi); extend it in B4.
- `data/menu_extract_schema.json` — Document AI Extract schema (B5).

`out/` is git-ignored; it may contain raw API responses, never the key.
