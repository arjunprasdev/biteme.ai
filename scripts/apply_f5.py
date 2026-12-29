"""Wire F5 into an F1–F4 checkout (idempotent). Run from repo root after extracting the F5 zip:
    python scripts/apply_f5.py [--check]
- frontend/src/App.tsx: mounts <VoiceLounge /> right after <RuntimeFoundation /> (renders nothing when the flag is off).
- docs/CONTRACTS.md: replaces any earlier §18 with docs/contracts/F5.md.
Checks: F4 applied (<V3Route screen="scan">); lib/supabase.ts exports `supabase`."""
from __future__ import annotations
import re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "frontend/src/App.tsx"
SUPA = ROOT / "frontend/src/lib/supabase.ts"
CONTRACTS = ROOT / "docs/CONTRACTS.md"
ADD = ROOT / "docs/F5.md"
IMPORT = 'import VoiceLounge from "./features/v3/VoiceLounge";'

def patch_app(src: str) -> str:
    if '<V3Route screen="scan"' not in src:
        raise SystemExit("apply_f5: F4 not applied (no <V3Route screen=\"scan\"> in App.tsx). Run apply_f4.py first.")
    if "<VoiceLounge />" not in src:
        new, n = re.subn(r"(<RuntimeFoundation\s*/>)", r"\1\n        <VoiceLounge />", src, count=1)
        if n != 1:
            raise SystemExit("apply_f5: <RuntimeFoundation /> not found in App.tsx; mount <VoiceLounge /> manually.")
        src = new
    if IMPORT not in src:
        src = IMPORT + "\n" + src
    return src

def check_supabase() -> None:
    s = SUPA.read_text(encoding="utf-8") if SUPA.exists() else ""
    if not re.search(r"export\s+(const|let|var)\s+supabase\b|export\s*\{[^}]*\bsupabase\b", s):
        raise SystemExit("apply_f5: lib/supabase.ts has no named export `supabase` (needed for the WS access token).")

def patch_contracts(body: str, add: str) -> str:
    out, skip = [], False
    for line in body.splitlines(keepends=True):
        if line.startswith("## "):
            skip = line.startswith("## 18. F5 ")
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
