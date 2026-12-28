from __future__ import annotations

import json
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    cors_origins: str = "http://localhost:5173"
    dev_auth_bypass: bool = False

    supabase_url: str = ""
    database_url: str = ""
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""

    sarvam_api_key: str = ""
    sarvam_base_url: str = "https://api.sarvam.ai"
    sarvam_chat_model: str = "sarvam-105b"
    sarvam_stt_model: str = "saaras:v4"
    sarvam_tts_model: str = "bulbul:v4-flash"
    sarvam_tts_speaker: str = "shubh_enhi_companion"
    sarvam_tts_speakers: str = "{}"
    sarvam_tts_fallback_model: str = "bulbul:v3"
    sarvam_tts_fallback_speaker: str = "shubh"
    sarvam_translate_model: str = "sarvam-translate:v1"

    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:admin@biteme.ai"

    followup_delay_min: int = 120
    followup_expires_hours: int = 18
    scheduler_enabled: bool = True
    scheduler_interval_sec: int = 30
    cron_secret: str = ""

    max_menu_images: int = Field(default=5)

    @property
    def cors_list(self) -> list[str]:
        value = self.cors_origins.strip()

        if value.startswith("["):
            return json.loads(value)
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def tts_speaker_map(self) -> dict[str, str]:
        try:
            m = json.loads(self.sarvam_tts_speakers or "{}")
            return m if isinstance(m, dict) else {}
        except json.JSONDecodeError:
            return {}


@lru_cache
def get_settings() -> Settings:
    return Settings()
