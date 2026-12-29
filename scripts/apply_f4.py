"""Wire F4 into an F1+F2+F3 checkout (idempotent). Run from repo root after extracting the F4 zip:
    python scripts/apply_f4.py [--check]
- frontend/src/App.tsx: wraps the /scan route element in <V3Route screen="scan" legacy={<ScanPage />} />.
- docs/CONTRACTS.md: replaces any earlier §17 with docs/contracts/F4.md.
Checks (no edits): F3 applied; frontend/src/lib/supabase.ts exports `supabase` (used for the storage upload)."""
from __future__ import annotations
import re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "frontend/src/App.tsx"
SUPA = ROOT / "frontend/src/lib/supabase.ts"
CONTRACTS = ROOT / "docs/CONTRACTS.md"
ADD = ROOT / "docs/F4.md"

def patch_app(src: str) -> str:
    if '<V3Route screen="home"' not in src:
        raise SystemExit("apply_f4: F3 not applied (no <V3Route screen=\"home\" ...> in App.tsx). Run apply_f3.py first.")
    if '<V3Route screen="scan"' in src:
        return src
    new, n = re.subn(r"element=\{<ScanPage\s*/>\}", 'element={<V3Route screen="scan" legacy={<ScanPage />} />}', src)
    if n != 1:
        raise SystemExit(f"apply_f4: expected one route element <ScanPage /> in App.tsx, found {n}; wrap it manually.")
    return new

def check_supabase() -> None:
    if not SUPA.exists():
        raise SystemExit("apply_f4: frontend/src/lib/supabase.ts not found; point menuUpload.ts at your Supabase client.")
    s = SUPA.read_text(encoding="utf-8")
    if not re.search(r"export\s+(const|let|var)\s+supabase\b|export\s*\{[^}]*\bsupabase\b", s):
        raise SystemExit("apply_f4: lib/supabase.ts has no named export `supabase`; adjust the import in lib/runtime/menuUpload.ts.")

def patch_contracts(body: str, add: str) -> str:
    out, skip = [], False
    for line in body.splitlines(keepends=True):
        if line.startswith("## "):
            skip = line.startswith("## 17. F4 ")
        if not skip:
            out.append(line)
    return "".join(out).rstrip() + "\n\n" + add.strip() + "\n"

def main(check: bool) -> None:
    check_supabase()
    a0, c0 = APP.read_text(encoding="utf-8"), CONTRACTS.read_text(encoding="utf-8")
    a1, c1 = patch_app(a0), patch_contracts(c0, ADD.read_text(encoding="utf-8"))
    changes = [n for n, (x, y) in {"frontend/src/App.tsx": (a0, a1), "docs/CONTRACTS.md": (c0, c1)}.items() if x != y]
    if not check:
        APP.write_text(a1, encoding="utf-8"); CONTRACTS.write_text(c1, encoding="utf-8")
    print(("Would change: " if check else "Changed: ") + (", ".join(changes) or "nothing (already applied)"))

if __name__ == "__main__":
    main("--check" in sys.argv[1:])
