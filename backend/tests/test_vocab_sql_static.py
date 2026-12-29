"""Offline twin of test_vocab_constraints: parse the CHECK lists straight from the SQL files
(no database needed, runs in CI). Later migrations override earlier ones, as in Postgres."""
from __future__ import annotations

import re
from pathlib import Path

from app.domain.vocab import DB_CHECKS

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "supabase" / "migrations"
V1 = Path(__file__).parent / "db" / "v1_baseline"

_TABLE = re.compile(r"(?:create table if not exists|alter table)\s+public\.(\w+)", re.I)
_CHECK = re.compile(r"check \((\w+) in \(([^)]*)\)\)", re.I)
_LOOP = re.compile(r"foreach t in array array\[([^\]]+)\] loop(.*?)end loop", re.I | re.S)


def parse_checks(files: list[Path]) -> dict[tuple[str, str], set[str]]:
    out: dict[tuple[str, str], set[str]] = {}
    for f in files:
        sql = re.sub(r"--[^\n]*", "", f.read_text())
        for m in _LOOP.finditer(sql):                      # do $$ foreach t ... check (col in ''a'',...)
            body = m.group(2)
            cm = re.search(r"check \((\w+) in '", body)
            if cm:
                vals = set(re.findall(r"''(\w+)''", body))
                for t in re.findall(r"'(\w+)'", m.group(1)):
                    out[(t, cm.group(1))] = vals
        sql = _LOOP.sub("", sql)
        table = None
        for m in re.finditer(f"{_TABLE.pattern}|{_CHECK.pattern}", sql, re.I):
            if m.group(1):
                table = m.group(1)
            elif table:
                out[(table, m.group(2))] = set(re.findall(r"'([^']*)'", m.group(3)))
    return out


def _files():
    v3 = sorted(MIGRATIONS.glob("0*.sql"))
    v1 = sorted(V1.glob("00[1-5]_*.sql")) if not any(p.name.startswith("001") for p in v3) else []
    return v1 + v3


def test_static_enums_match_sql():
    parsed = parse_checks(_files())
    bad = {f"{t}.{c}": (sorted(parsed.get((t, c), [])), sorted(e.value for e in enum))
           for (t, c), enum in DB_CHECKS.items() if parsed.get((t, c)) != {e.value for e in enum}}
    assert not bad, bad


def test_parser_sees_v3_overrides():
    parsed = parse_checks(_files())
    assert "assistant" in parsed[("meal_logs", "source")]          # 006 replaced 002's list
    assert "usda" in parsed[("reco_items", "provenance")]          # 006 loop replaced 001/003
