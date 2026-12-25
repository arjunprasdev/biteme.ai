"""Sarvam Prism decisions API (POST /v2/systemone): calibrated yes/no, choice, score."""
from typing import Any

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.core.jsonutil import to_plain
from app.core.tracing import traced
from app.providers.client import get_client


def yes_no(instructions: str, true_when: str | None = None, false_when: str | None = None) -> dict:
    q: dict = {"type": "noul", "instructions": instructions}
    if true_when and false_when:
        q["criteria"] = {"true": true_when, "false": false_when}
    return q


def choice(instructions: str, options: dict[str, str]) -> dict:
    return {"type": "choice", "instructions": instructions, "criteria": options}


def score(instructions: str, levels_low_to_high: list[str]) -> dict:
    return {"type": "score", "instructions": instructions, "criteria": levels_low_to_high}


@traced("decisions")
def decide(state: Any, questions: dict[str, dict]) -> dict[str, dict]:
    """state: text or JSON-able dict/list (no images). Returns {question_id: plain dict}.
    noul answers -> {'noul': p_yes}; choice -> {'choice','confidence','probabilities'};
    score -> {'score','confidence','legend','probabilities'}."""
    try:
        resp = get_client().decisions.create(model=get_settings().decision_model,
                                             state=state, questions=questions)
    except Exception as e:  # noqa: BLE001
        raise ProviderError("decisions", str(e)) from e
    return {k: to_plain(v) for k, v in resp.answers.items()}
