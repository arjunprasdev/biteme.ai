"""Per-tool token / unit / cost report from ai_usage (B9).

    python -m scripts.usage_report [--dsn $DATABASE_URL] [--hours 24] [--by tool,provider,model] [--json]

`cost` is NULL (shown as '-') until prices are filled in data/pricing_v1.json or BITEME_PRICING_FILE;
`unpriced` counts the rows without a cost.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.usage import summary  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=os.environ.get("DATABASE_URL"))
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--by", default="tool,provider,model")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if not a.dsn:
        ap.error("--dsn or DATABASE_URL required")
    with psycopg.connect(a.dsn, row_factory=dict_row) as c:
        rows = summary(c, since_hours=a.hours, group=tuple(x.strip() for x in a.by.split(",")))
    if a.json:
        print(json.dumps(rows, default=str, indent=1))
        return 0
    if not rows:
        print("no usage rows in the window")
        return 0
    cols = list(rows[0])
    w = {k: max(len(k), *(len("-" if r[k] is None else str(r[k])) for r in rows)) for k in cols}
    print("  ".join(k.ljust(w[k]) for k in cols))
    for r in rows:
        print("  ".join(("-" if r[k] is None else str(r[k])).ljust(w[k]) for k in cols))
    return 0


if __name__ == "__main__":
    sys.exit(main())
