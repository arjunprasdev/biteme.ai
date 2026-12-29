"""Seed public.trusted_domains from data/trusted_domains_v1.json (B6). Idempotent; never deactivates rows that an
operator added by hand. After changing the list, rebuild the agent spec (allowed_domains changes the agent
version, so the deploy gate requires a fresh eval — scripts/deploy_research_agent.py).

  python -m scripts.seed_trusted_domains --dsn $DB
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
DATA = Path(__file__).resolve().parents[1] / "data" / "trusted_domains_v1.json"


def seed(conn) -> int:
    rows = json.loads(DATA.read_text())["domains"]
    for r in rows:
        conn.execute(
            """insert into public.trusted_domains (domain, category, region_key, active, notes)
               values (%s, %s, %s, true, %s)
               on conflict (domain) do update set category = excluded.category, region_key = excluded.region_key,
                   notes = excluded.notes, updated_at = now()""",
            (r["domain"].lower(), r["category"], r["region_key"], r["notes"]))
    return len(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    a = ap.parse_args()
    with psycopg.connect(a.dsn) as c:
        print(f"trusted_domains: {seed(c)} rows upserted")
        c.commit()
