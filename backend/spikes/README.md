# Phase B0 — Sarvam capability spikes

Purpose: replace assumptions in ARCHITECTURE-v3.1 with measured facts before B1+ build on them.
These scripts are **not** imported by the app.

## Setup
```bash
cd backend/spikes
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-spikes.txt
export SARVAM_API_KEY=sk_...                           # same key the backend uses
```

## Run
| Command | What it measures | Needs |
|---|---|---|
| `python run_all.py` | everything below, in order, then renders the facts table | key |
| `python make_samples.py` | writes synthetic menus + a receipt to `samples/` | — |
| `python s01_chat.py --runs 5` | v2 chat: TTFT, tok/s, tool calling, parallel calls, json_schema — both 105B models | key |
| `python s02_router_decisions.py` | Clef vs Sarvam Prism on 25 intents / 30 golden utterances → router go/no-go | key |
| `python s03_embeddings.py` | EmbeddingGemma 2 dimension, batch latency, cross-script retrieval | key |
| `python s04_tts_stream.py [--extra ta-IN:<persona>]` | Bulbul v4 Flash WebSocket first-audio latency; writes `samples/tts_*.wav` | key |
| `python s05_stt_realtime.py [--audio my.wav]` | Saaras v4 realtime: partials, end-of-turn, message types | key, s04 output or a WAV |
| `python s06_docai_menu.py [--mode advanced]` | Document AI Extract per page and merged; Classify raw response | key, samples |
| `python s07_managed_agent.py` | Managed Agents: web_search allow-list + local function tool round trip | key, `sarvam-managed-agents` |
| `python s08_gemma_menu.py` | optional Gemma 4 image read vs Extract | key, s06 results |
| `python run_all.py --report-only` | re-render `docs/handoff/B0-facts.generated.md` | results/ |
| `python -m pytest -q test_offline.py` | offline harness checks (mocked HTTP, no key) | — |

Results land in `results/<spike>.json` (facts, errors, trimmed raw payloads). Copy the decisions into
`docs/handoff/HANDOFF-B0.md` → "Facts table" and "Go/no-go".

**Cost note:** one full run is small (a few hundred chat calls' worth of tokens, ~10 Extract pages, ~10 TTS
sentences). `s07` creates and deletes a temporary agent (`--keep` to inspect it in the dashboard).
