"""Wire F3 into an F1+F2 checkout (idempotent). Run from repo root after extracting the F3 zip:
    python scripts/apply_f3.py [--check]
- frontend/src/App.tsx: wraps the /, /cook and /today route elements in <V3Route ... legacy={<Page />} />
  (the page imports stay used, so noUnusedLocals is safe) and adds the V3Route import once.
- docs/CONTRACTS.md: replaces any earlier §16 with docs/contracts/F3.md.
Requires F1+F2 (scripts/apply_f1_f2.py already applied)."""
from __future__ import annotations
import re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "frontend/src/App.tsx"
CONTRACTS = ROOT / "docs/CONTRACTS.md"
ADD = ROOT / "docs/F3.md"
IMPORT = 'import V3Route from "./features/v3/V3Route";'
ROUTES = {"HomePage": "home", "CookPage": "cook", "TodayPage": "today"}

def patch_app(src: str) -> str:
    if "<RuntimeFoundation />" not in src:
        raise SystemExit("apply_f3: F1+F2 not applied (no <RuntimeFoundation /> in App.tsx). Run apply_f1_f2.py first.")
    for page, screen in ROUTES.items():
        if f'<V3Route screen="{screen}"' in src:
            continue
        new, n = re.subn(r"element=\{<" + page + r"\s*/>\}", f'element={{<V3Route screen="{screen}" legacy={{<{page} />}} />}}', src)
        if n != 1:
            raise SystemExit(f"apply_f3: expected one route element <{page} /> in App.tsx, found {n}; wrap it manually.")
        src = new
    if IMPORT not in src:
        src = IMPORT + "\n" + src
    return src

def patch_contracts(body: str, add: str) -> str:
    out, skip = [], False
    for line in body.splitlines(keepends=True):
        if line.startswith("## "):
            skip = line.startswith("## 16. F3 ")
        if not skip:
            out.append(line)
    return "".join(out).rstrip() + "\n\n" + add.strip() + "\n"

def main(check: bool) -> None:
    a0, c0 = APP.read_text(encoding="utf-8"), CONTRACTS.read_text(encoding="utf-8")
    a1, c1 = patch_app(a0), patch_contracts(c0, ADD.read_text(encoding="utf-8"))
    changes = [n for n, (x, y) in {"frontend/src/App.tsx": (a0, a1), "docs/CONTRACTS.md": (c0, c1)}.items() if x != y]
    if not check:
        APP.write_text(a1, encoding="utf-8"); CONTRACTS.write_text(c1, encoding="utf-8")
    print(("Would change: " if check else "Changed: ") + (", ".join(changes) or "nothing (already applied)"))

if __name__ == "__main__":
    main("--check" in sys.argv[1:])
