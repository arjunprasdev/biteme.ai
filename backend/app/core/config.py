"""Central settings. Every model ID lives here so swapping models never touches code."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    sarvam_api_key: str

    stt_model: str = "saaras:v4"
    tts_model: str = "bulbul:v4-flash"
    tts_fallback_model: str = "bulbul:v3"      # Malayalam/Odia + any language without a v4 persona
    tts_fallback_speaker: str = "shubh"        # v3 short name (v3 short names are rejected by v4)
    tts_beta_model: str | None = None
    use_beta_tts: bool = False

    llm_model_chat: str = "sarvam-105b-conversations"   # low-latency voice turns
    llm_model_reasoning: str = "sarvam-105b"            # menu structuring / heavier work
    translate_model: str = "mayura:v1"                  # 11 langs, colloquial modes, auto-detect
    translate_model_wide: str = "sarvam-translate:v1"   # 22 langs, formal only, explicit source
    decision_model: str = "sarvam-prism"

    docai_poll_interval_s: float = 2.0
    docai_timeout_s: float = 90.0

    stt_max_seconds: int = 30          # REST limit; frontend should cap recordings at ~25 s
    tts_max_chars: int = 2500
    voice_reply_max_chars: int = 300   # keep spoken replies short

    call_log_path: str = "logs/api_calls.jsonl"
    db_path: str = "data/app.db"
    nutrition_csv_path: str = "data/katori.csv"
    enable_debug_routes: bool = True
    cors_origins: list[str] = ["http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
