"""BiteMe.ai settings. Every model ID and external endpoint lives here."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "BiteMe.ai"

    # Sarvam
    sarvam_api_key: str = ""
    stt_model: str = "saaras:v4"
    tts_model: str = "bulbul:v4-flash"
    tts_fallback_model: str = "bulbul:v3"
    tts_fallback_speaker: str = "shubh"
    tts_beta_model: str | None = None
    use_beta_tts: bool = False
    llm_model_chat: str = "sarvam-105b-conversations"
    llm_model_reasoning: str = "sarvam-105b"
    translate_model: str = "mayura:v1"
    translate_model_wide: str = "sarvam-translate:v1"
    decision_model: str = "sarvam-prism"
    docai_poll_interval_s: float = 2.0
    docai_timeout_s: float = 120.0
    tts_max_chars: int = 2500
    voice_reply_max_chars: int = 320

    # Supabase
    supabase_url: str = ""
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""
    database_url: str = ""
    menu_bucket: str = "menu-images"

    # Web push
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:team@biteme.ai"

    # Menu scan limits
    max_menu_images: int = 6
    max_menu_items_ranked: int = 40
    ocr_concurrency: int = 3

    # Ranking weights / thresholds (ARCHITECTURE.md §6.3–6.4)
    w_goal_fit: float = 0.40
    w_budget_fit: float = 0.20
    w_gap_fit: float = 0.15
    w_habit: float = 0.15
    w_confidence: float = 0.10
    t_best: float = 0.70
    t_better: float = 0.55
    t_good: float = 0.40

    call_log_path: str = "logs/api_calls.jsonl"
    enable_debug_routes: bool = True
    cors_origins: list[str] = ["http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
