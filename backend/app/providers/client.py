from functools import lru_cache

from sarvamai import SarvamAI

from app.core.config import get_settings


@lru_cache
def get_client() -> SarvamAI:
    return SarvamAI(api_subscription_key=get_settings().sarvam_api_key)
