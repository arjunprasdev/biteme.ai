"""Privacy guard for everything that crosses to the hosted agent (B6 invariant: no user identifiers).

Jobs carry only dish, portion and region_key. Every function-call argument the agent sends back is checked
before a tool runs; anything that looks like a user identifier is refused (the tool is not executed)."""
from __future__ import annotations

import re
from typing import Any

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[a-z]{2,}", re.I)
_PHONE = re.compile(r"(?:\+?\d[\s\-()]?){10,}")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}")
_URL = re.compile(r"^https?://", re.I)
FORBIDDEN_KEYS = frozenset({"user_id", "userid", "user", "uid", "email", "phone", "mobile", "address", "profile",
                            "account", "device_id", "session_user", "auth", "token", "jwt"})
JOB_KEYS = frozenset({"dish", "portion", "region_key"})


def identifier_problems(value: Any, path: str = "args") -> list[str]:
    """Paths of values that look like user identifiers (UUIDs, e-mails, phone numbers, tokens, id-ish keys).
    URLs are allowed (citations) but checked for e-mails/UUIDs inside the query string as well."""
    out: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            if str(k).lower() in FORBIDDEN_KEYS:
                out.append(f"{path}.{k}")
            out += identifier_problems(v, f"{path}.{k}")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            out += identifier_problems(v, f"{path}[{i}]")
    elif isinstance(value, str):
        s = value if not _URL.match(value) else value.split("?", 1)[-1] if "?" in value else ""
        if _UUID.search(s) or _EMAIL.search(s) or _JWT.search(s) or _PHONE.search(s):
            out.append(path)
    return out


def assert_job_clean(job: dict) -> dict:
    """The job payload itself: exactly dish/portion/region_key, no identifier-like values."""
    extra = set(job) - JOB_KEYS
    if extra:
        raise ValueError(f"research job has non-allowed keys: {sorted(extra)}")
    bad = identifier_problems(job, "job")
    if bad:
        raise ValueError(f"research job contains identifier-like values: {bad}")
    return job
