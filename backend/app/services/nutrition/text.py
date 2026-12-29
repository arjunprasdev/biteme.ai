"""Name normalisation for dish/ingredient matching.

MERGE NOTE: if the v1 repo already has a normaliser used to fill foods.name_norm (ingest_indb.py),
replace `norm` with it — names must be normalised the same way on both sides."""
from __future__ import annotations

import re
import unicodedata

_PUNCT = re.compile(r"[^a-z0-9]+")


def norm(s: str | None) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return _PUNCT.sub(" ", s.lower()).strip()


def words(s: str) -> list[str]:
    return norm(s).split()


def has_phrase(name_norm: str, phrase: str) -> bool:
    return f" {norm(phrase)} " in f" {name_norm} "
