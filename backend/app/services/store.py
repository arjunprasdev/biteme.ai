"""Tiny SQLite store: one profile per device, meals, and session state (JSON)."""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import date

from app.core.config import get_settings
from app.schemas.models import MealLog, Profile


@contextmanager
def _db():
    path = get_settings().db_path
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    con = sqlite3.connect(path)
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init() -> None:
    with _db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS profiles (device_id TEXT PRIMARY KEY, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS meals (id INTEGER PRIMARY KEY AUTOINCREMENT, device_id TEXT,
            day TEXT, data TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS sessions (session_id TEXT PRIMARY KEY, device_id TEXT,
            data TEXT NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
        """)


def get_profile(device_id: str) -> Profile:
    with _db() as c:
        row = c.execute("SELECT data FROM profiles WHERE device_id=?", (device_id,)).fetchone()
    return Profile.model_validate_json(row[0]) if row else Profile()


def save_profile(device_id: str, p: Profile) -> Profile:
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO profiles VALUES (?,?)", (device_id, p.model_dump_json()))
    return p


def add_meal(device_id: str, m: MealLog) -> None:
    with _db() as c:
        c.execute("INSERT INTO meals (device_id, day, data) VALUES (?,?,?)",
                  (device_id, date.today().isoformat(), m.model_dump_json()))


def day_totals(device_id: str) -> dict:
    with _db() as c:
        rows = c.execute("SELECT data FROM meals WHERE device_id=? AND day=?",
                         (device_id, date.today().isoformat())).fetchall()
    meals = [MealLog.model_validate_json(r[0]) for r in rows]
    return {
        "meals": [m.model_dump() for m in meals],
        "kcal_low": sum(m.kcal_low * m.portion for m in meals),
        "kcal_high": sum(m.kcal_high * m.portion for m in meals),
        "protein_g": sum((m.protein_g or 0) * m.portion for m in meals),
    }


def get_session(session_id: str) -> dict:
    with _db() as c:
        row = c.execute("SELECT data FROM sessions WHERE session_id=?", (session_id,)).fetchone()
    return json.loads(row[0]) if row else {"state": "CONTEXT", "dishes": [], "history": []}


def save_session(session_id: str, device_id: str, data: dict) -> None:
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO sessions (session_id, device_id, data) VALUES (?,?,?)",
                  (session_id, device_id, json.dumps(data, ensure_ascii=False)))
