# Backend: table-side food companion (Sarvam AI Year-End Hackathon)

## Setup
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # add SARVAM_API_KEY
python -m scripts.smoke_test    # Day-1 API check (add --menu path.jpg --menu-lang ta-IN for Doc AI)
uvicorn app.main:app --reload   # Swagger at http://localhost:8000/docs
```

## Layout (layers only depend downward)
```
app/
  core/        config (all model IDs), errors, tracing (latency log), json helpers
  providers/   one thin wrapper per Sarvam product: stt, tts, llm, translate, decisions, docai
               + languages.py (which language works with which product, voice routing)
  services/    product logic: menu, nutrition, scoring (Prism), waiter, orchestrator, store
  schemas/     pydantic contracts shared with the frontend
  api/routes/  core.py (product API), debug.py (one endpoint per provider)
scripts/smoke_test.py
```
Rules: routes call services; services call providers; only providers import `sarvamai`.
Swapping a model = edit `.env`. Swapping a vendor = edit one provider file.

## Product API (frontend contract)
Header `X-Device-Id: <uuid from localStorage>` on every call.

| Method | Path | Body (form) | Returns |
|---|---|---|---|
| GET/PUT | /api/profile | Profile JSON | Profile |
| POST | /api/menu/text | session_id, menu_text | DishRecommendation[] |
| POST | /api/menu/image | session_id, language, image | DishRecommendation[] |
| POST | /api/voice/turn | session_id, audio (webm), speak | VoiceTurnResponse (audio_b64 = wav) |
| POST | /api/waiter/speak | text, waiter_language | text_for_waiter, audio_b64 |
| POST | /api/waiter/listen | user_language, audio | english, for_user |
| GET | /api/day | | today's totals |

## Day-1 TODOs (things not verifiable without your key)
1. Fill `V4_VOICES` in `app/providers/languages.py` for ta/kn/te/... from the Bulbul voice catalog.
2. Put the beta Bulbul model ID in `.env` (`TTS_BETA_MODEL`), test via `/debug/tts?use_beta=true`.
3. Run Doc AI on one menu and inspect `scripts/out/docai_raw.txt`; adjust `_flatten` if needed.
4. Download Katori CSV to `data/katori.csv`; check column names match `services/nutrition.py`.
5. Record per-call latency (logs) and credit usage (Indus) in the README.

## Known limits
- STT REST: clips <= 30 s -> frontend caps recordings at 25 s.
- Bulbul: 11 languages; Malayalam/Odia use bulbul:v3. Other Saaras languages: text reply + spoken fallback.
- Prism: text/JSON only (no images). Doc AI is async -> show a "reading menu" state.
- Calorie values are estimates shown as ranges (Katori reference +/-15%, or LLM estimate marked low confidence).
