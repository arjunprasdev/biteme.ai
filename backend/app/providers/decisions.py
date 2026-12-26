"""Sarvam Prism (POST /v2/systemone): calibrated yes/no, choice and score in one call."""
from typing import Any

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.core.jsonutil import to_plain
from app.core.tracing import traced
from app.providers.client import get_client


def yes_no(instructions: str) -> dict:
    return {"type": "noul", "instructions": instructions}


def choice(instructions: str, options: dict[str, str]) -> dict:
    return {"type": "choice", "instructions": instructions, "criteria": options}


def score(instructions: str, levels_low_to_high: list[str]) -> dict:
    return {"type": "score", "instructions": instructions, "criteria": levels_low_to_high}


@traced("decisions")
def decide(state: Any, questions: dict[str, dict]) -> dict[str, dict]:
    if not questions:
        return {}
    try:
        r = get_client().decisions.create(model=get_settings().decision_model, state=state, questions=questions)
    except Exception as e:  # noqa: BLE001
        raise ProviderError("decisions", str(e)) from e
    return {k: to_plain(v) for k, v in r.answers.items()}
