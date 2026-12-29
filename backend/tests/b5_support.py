"""B5 test helpers: a scripted Document AI fake and a temp image store."""
from __future__ import annotations

import threading

from app.providers.sarvam_docai import DocAIRejected


class Crash(BaseException):
    """Escapes every `except Exception` — simulates the worker process dying mid-step."""


class FakeDocAI:
    """Per page file name (e.g. 'p1.jpg') a spec:
        {"items": [...], "annotations": ..., "final": "completed"|"failed"|"rejected", "running_polls": 0,
         "reject_submit": bool, "crash_on_submit": bool}
    Honours Idempotency-Key: the same key returns the same job id (as Document AI does)."""
    mode = "basic"

    def __init__(self, specs: dict[str, dict]):
        self.specs = specs
        self.jobs: dict[str, str] = {}          # idem -> job id
        self.job_file: dict[str, str] = {}      # job id -> file name
        self.submits: list[tuple[str, str]] = []
        self.polls: dict[str, int] = {}
        self.log: list[tuple[str, str]] = []    # ("submit"|"wait"|"results", file)
        self.lock = threading.Lock()

    def submit_extract(self, data: bytes, filename: str, idempotency_key: str) -> str:
        spec = self.specs[filename]
        if spec.get("crash_on_submit"):
            spec["crash_on_submit"] = False
            raise Crash(filename)
        if spec.get("reject_submit"):
            raise DocAIRejected(400, "unsupported image")
        with self.lock:
            self.submits.append((idempotency_key, filename))
            self.log.append(("submit", filename))
            job = self.jobs.setdefault(idempotency_key, f"job-{len(self.jobs) + 1}")
            self.job_file[job] = filename
            return job

    def wait(self, job_id: str, max_seconds: float) -> str:
        f = self.job_file[job_id]
        with self.lock:
            self.log.append(("wait", f))
            n = self.polls[job_id] = self.polls.get(job_id, 0) + 1
        spec = self.specs[f]
        return "running" if n <= spec.get("running_polls", 0) else spec.get("final", "completed")

    def results(self, job_id: str) -> dict:
        f = self.job_file[job_id]
        self.log.append(("results", f))
        spec = self.specs[f]
        return {"result": {"items": spec["items"]}, "annotations": spec.get("annotations")}


def write_pages(root, user, scan: str, files: dict[str, bytes]) -> list[str]:
    paths = []
    for name, data in files.items():
        p = root / str(user) / scan / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        paths.append(f"{user}/{scan}/{name}")
    return paths
