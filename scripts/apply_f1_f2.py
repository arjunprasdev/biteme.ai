"""Apply the combined F1+F2 overlay wiring to an existing feat/p2MC checkout (idempotent).

Run from the repository root AFTER extracting the overlay zip:
    python scripts/apply_f1_f2.py            # apply
    python scripts/apply_f1_f2.py --check    # report only, change nothing

What it does
  1. frontend/src/App.tsx   exactly one `import RuntimeFoundation ...` and exactly one `<RuntimeFoundation />`,
                            mounted as the first child of <div className="app"> inside <VoiceCtx.Provider>.
                            (Fixes the earlier F1 state where the import existed without the mount, which
                            fails `tsc -b` with noUnusedLocals.)
  2. frontend/public/sw.js  appends the Background Sync handler once.
  3. frontend/.env.example  adds VITE_RUNTIME_V3=false once.
  4. docs/CONTRACTS.md      replaces any earlier F1/F2 sections (14/15) with docs/contracts/F1-F2.md.
  5. removes files made obsolete by the earlier F2 drop (docs/contracts/F2.md, scripts/apply_f2_contracts.py).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "frontend/src/App.tsx"
SW = ROOT / "frontend/public/sw.js"
ENV = ROOT / "frontend/.env.example"
CONTRACTS = ROOT / "docs/CONTRACTS.md"
ADDITION = ROOT / "docs/contracts/F1-F2.md"
OBSOLETE = [ROOT / "docs/contracts/F2.md", ROOT / "scripts/apply_f2_contracts.py"]

IMPORT = 'import RuntimeFoundation from "./components/RuntimeFoundation";'
IMPORT_RE = re.compile(r"^[ \t]*import\s+RuntimeFoundation\s+from\s+[\"']\./components/RuntimeFoundation(?:\.tsx)?[\"'];?[ \t]*\r?\n", re.M)
MOUNT_RE = re.compile(r"^[ \t]*<RuntimeFoundation\s*/>[ \t]*\r?\n", re.M)
APP_DIV_RE = re.compile(r'<div className="app">[^\n]*\n')

SW_HANDLER = """
// F1: Background Sync wakes open BiteMe.ai windows; the page drains the IndexedDB queue with the
// current session. No token is stored in the worker.
self.addEventListener("sync", (e) => {
  if (e.tag !== "biteme-f1-writes") return;
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
    for (const client of clients) client.postMessage({ type: "biteme:sync" });
  }));
});
"""


class Failure(Exception):
    pass


def patch_app(src: str) -> str:
    src = IMPORT_RE.sub("", src)
    src = MOUNT_RE.sub("", src)
    provider = src.find("<VoiceCtx.Provider")
    if provider < 0:
        raise Failure("App.tsx: <VoiceCtx.Provider not found — mount <RuntimeFoundation /> manually (see HANDOFF-F1).")
    m = APP_DIV_RE.search(src, provider)
    if not m:
        raise Failure('App.tsx: <div className="app"> after <VoiceCtx.Provider not found — mount manually.')
    line_start = src.rfind("\n", 0, m.start()) + 1
    indent = re.match(r"[ \t]*", src[line_start:m.start()]).group(0) + "  "
    src = src[:m.end()] + f"{indent}<RuntimeFoundation />\n" + src[m.end():]
    return IMPORT + "\n" + src


def patch_contracts(body: str, addition: str) -> str:
    lines = body.splitlines(keepends=True)
    out, skipping = [], False
    for line in lines:
        if line.startswith("## "):
            skipping = bool(re.match(r"## 1[45]\. F[12] ", line))
        if not skipping:
            out.append(line)
    return "".join(out).rstrip() + "\n\n" + addition.strip() + "\n"


def main(check: bool) -> int:
    changes: list[str] = []
    for p in (APP, SW, CONTRACTS, ADDITION):
        if not p.is_file():
            raise Failure(f"missing {p.relative_to(ROOT)} — run from the repo root after extracting the overlay")

    app_old = APP.read_text(encoding="utf-8")
    app_new = patch_app(app_old)
    assert app_new.count(IMPORT) == 1 and len(MOUNT_RE.findall(app_new)) == 1
    if app_new != app_old:
        changes.append("frontend/src/App.tsx: RuntimeFoundation import + single mount")

    sw_old = SW.read_text(encoding="utf-8")
    sw_new = sw_old if "biteme-f1-writes" in sw_old else sw_old.rstrip() + "\n" + SW_HANDLER
    if sw_new != sw_old:
        changes.append("frontend/public/sw.js: Background Sync handler")

    env_old = ENV.read_text(encoding="utf-8") if ENV.exists() else ""
    env_new = env_old if re.search(r"^VITE_RUNTIME_V3=", env_old, re.M) else (
        env_old.rstrip() + ("\n\n" if env_old.strip() else "")
        + "# F1 runtime panel; enable only after the v3 runtime is installed on the API\nVITE_RUNTIME_V3=false\n")
    if env_new != env_old:
        changes.append("frontend/.env.example: VITE_RUNTIME_V3")

    c_old = CONTRACTS.read_text(encoding="utf-8")
    c_new = patch_contracts(c_old, ADDITION.read_text(encoding="utf-8"))
    if c_new != c_old:
        changes.append("docs/CONTRACTS.md: sections 14 (F1) and 15 (F2)")

    stale = [p for p in OBSOLETE if p.exists()]
    changes += [f"remove {p.relative_to(ROOT)}" for p in stale]

    if check:
        print("Would change:" if changes else "Already applied.", *changes, sep="\n  ")
        return 0
    APP.write_text(app_new, encoding="utf-8")
    SW.write_text(sw_new, encoding="utf-8")
    ENV.write_text(env_new, encoding="utf-8")
    CONTRACTS.write_text(c_new, encoding="utf-8")
    for p in stale:
        p.unlink()
    print("Applied:" if changes else "Already applied.", *changes, sep="\n  ")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main("--check" in sys.argv[1:]))
    except Failure as e:
        sys.exit(f"apply_f1_f2: {e}")
