"""Sarvam Vision via Document AI 'parse' (async job: submit -> poll -> results).
The results block shape is flattened defensively; verify once with a real menu."""
import time

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.core.jsonutil import to_plain
from app.core.tracing import traced
from app.providers.client import get_client

TERMINAL = {"completed", "partially_completed", "failed", "rejected"}
TEXT_KEYS = {"text", "content", "markdown", "md", "html"}


def _flatten(o, out: list[str]):
    if isinstance(o, dict):
        for k, v in o.items():
            if k in TEXT_KEYS and isinstance(v, str) and v.strip():
                out.append(v.strip())
            else:
                _flatten(v, out)
    elif isinstance(o, list):
        for v in o:
            _flatten(v, out)


@traced("docai")
def parse_image(image: bytes, *, filename: str, content_type: str, language: str) -> tuple[str, str]:
    s, c = get_settings(), get_client()
    try:
        job = c.doc_ai.parse(file=[(filename, image, content_type)], language=language)
        deadline = time.monotonic() + s.docai_timeout_s
        while True:
            st = c.doc_ai.get_status(job_id=job.job_id)
            if st.status in TERMINAL:
                break
            if time.monotonic() > deadline:
                raise ProviderError("docai", "timeout", retryable=True)
            time.sleep(s.docai_poll_interval_s)
        if st.status not in ("completed", "partially_completed"):
            raise ProviderError("docai", f"job {st.status}")
        raw = to_plain(c.doc_ai.get_results(job_id=job.job_id))
    except ProviderError:
        raise
    except Exception as e:  # noqa: BLE001
        raise ProviderError("docai", str(e)) from e
    parts: list[str] = []
    _flatten(raw, parts)
    return "\n".join(parts), job.job_id
