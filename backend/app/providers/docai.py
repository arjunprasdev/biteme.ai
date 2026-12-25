"""Sarvam Vision via Document AI 'parse' (async job: submit -> poll -> fetch).
NOTE: get_results() block shape is not fully documented in what we checked, so we
flatten every text-like field. Inspect raw output in the smoke test on Day 1."""
import time
from dataclasses import dataclass

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.core.jsonutil import to_plain
from app.core.tracing import traced
from app.providers.client import get_client

TERMINAL = {"completed", "partially_completed", "failed", "rejected"}
TEXT_KEYS = {"text", "content", "markdown", "md", "html"}


@dataclass
class ParsedDoc:
    text: str
    status: str
    job_id: str
    raw: object


def _flatten(obj, out: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in TEXT_KEYS and isinstance(v, str) and v.strip():
                out.append(v.strip())
            else:
                _flatten(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _flatten(v, out)


@traced("docai")
def parse_image(image: bytes, *, filename: str = "menu.jpg", content_type: str = "image/jpeg",
                language: str = "en-IN") -> ParsedDoc:
    """language: dominant script of the document, e.g. 'ta-IN' (Doc AI uses 'or-IN' for Odia)."""
    s = get_settings()
    client = get_client()
    try:
        job = client.doc_ai.parse(file=[(filename, image, content_type)], language=language)
        deadline = time.monotonic() + s.docai_timeout_s
        while True:
            st = client.doc_ai.get_status(job_id=job.job_id)
            if st.status in TERMINAL:
                break
            if time.monotonic() > deadline:
                raise ProviderError("docai", f"timeout after {s.docai_timeout_s}s", retryable=True)
            time.sleep(s.docai_poll_interval_s)
        if st.status not in ("completed", "partially_completed"):
            raise ProviderError("docai", f"job ended with status {st.status}")
        raw = to_plain(client.doc_ai.get_results(job_id=job.job_id))
    except ProviderError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ProviderError("docai", str(e)) from e

    parts: list[str] = []
    _flatten(raw, parts)
    return ParsedDoc(text="\n".join(parts), status=st.status, job_id=job.job_id, raw=raw)
