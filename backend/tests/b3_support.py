"""Shared B3 test helpers: committed users (multi-connection tests), fake resolver, fake menu reader."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

import psycopg

from app.domain.contracts import Nutrition, SourceRef
from app.services.nutrition.resolver import Resolution

KCAL = {"dal": 180, "dal tadka": 180, "rice": 200, "chapati": 120, "paneer tikka": 320, "masala dosa": 390,
        "idli": 120, "coffee": 90}


class FakeResolver:
    calls: list = []

    def __init__(self, conn=None):
        pass

    def resolve(self, dish, portion=None, place=None, region_key=None, *, declared=None, **kw):
        FakeResolver.calls.append(dish)
        if declared:
            n = Nutrition(kcal=declared["kcal"], provenance="declared", confidence=0.9,
                          sources=[SourceRef(**declared["source"])])
            return Resolution(nutrition=n, rung="declared")
        kcal = KCAL.get(dish.lower().strip(), 250)
        n = Nutrition(kcal=kcal, protein_g=5, provenance="indb", confidence=0.8,
                      sources=[SourceRef(title="Indian Nutrient Databank (INDB)")])
        return Resolution(nutrition=n, rung="indb")


def make_user(dsn: str) -> uuid.UUID:
    uid = uuid.uuid4()
    with psycopg.connect(dsn) as c:
        c.execute("insert into auth.users (id) values (%s)", (uid,))
        c.execute("insert into public.profiles (user_id) values (%s)", (uid,))
    return uid


def drop_user(dsn: str, uid) -> None:
    with psycopg.connect(dsn) as c:
        c.execute("delete from public.outbox where user_id = %s", (uid,))
        c.execute("delete from auth.users where id = %s", (uid,))


class FileLogReader:
    """Menu reader for crash tests: logs every read_page call to a file; optional sleep on a given page."""

    def __init__(self, log_path: str, slow_page: str | None = None, sleep: float = 0.0):
        self.log_path, self.slow_page, self.sleep = Path(log_path), slow_page, sleep

    def read_page(self, path: str) -> list[dict]:
        with self.log_path.open("a") as f:
            f.write(json.dumps({"page": path, "t": time.time()}) + "\n")
        if path == self.slow_page and self.sleep:
            time.sleep(self.sleep)
        n = path.rsplit("/", 1)[-1].split(".")[0]
        return [{"name": f"Paneer tikka", "price": 320.0, "currency": "INR", "declared_kcal": None,
                 "confidence": {"name": 0.92}},
                {"name": f"Masala dosa {n}", "price": 180.0, "currency": "INR", "declared_kcal": 390.0,
                 "confidence": {"name": 0.88}}]

    def read_text(self, text: str) -> list[dict]:
        return [{"name": l.strip(), "confidence": {"name": 0.9}} for l in text.splitlines() if l.strip()]
