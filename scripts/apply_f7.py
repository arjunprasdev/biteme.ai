"""Wire F7 into an F1–F6 checkout (idempotent). Run from the repo root after extracting the F7 zip:
    python scripts/apply_f7.py [--check]
The zip already replaced: public/sw.js (+ new public/sw-deeplink.js), the F3–F6 CSS files, V3Route, VoiceLounge,
AssistantPanel and the F6 personal components (brand strings). This script edits the files it cannot replace:
- frontend/src/App.tsx: /you page becomes a lazy chunk; the nav mic and useVoice().open open the Voice Lounge when
  VITE_RUNTIME_V3 is on (one voice entry point), the v1 VoiceOverlay when it is off.
- frontend/src/main.tsx: imports styles/f7.css (focus ring, sr-only, reduced motion) and lib/pwa/earlyDeepLink.
- frontend/vite.config.ts: vendor chunks + chunk warning back to 500 KB.
- frontend/index.html: meta description + mobile-web-app-capable.
- frontend/public/manifest.webmanifest: "id" and "lang".
- frontend/package.json: scripts test:f7 and release:check.
- frontend/src/components/voice/BlobMascot.tsx: deleted when nothing imports it (the lounge uses the brand Mascot).
- docs/CONTRACTS.md: replaces any earlier §20 with docs/contracts/F7.md.
Every anchor is checked before anything is written; a missing anchor stops the script with a manual instruction."""
from __future__ import annotations
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FE = ROOT / "frontend"
APP, MAIN, VITE = FE / "src/App.tsx", FE / "src/main.tsx", FE / "vite.config.ts"
HTML, MANIFEST, PKG = FE / "index.html", FE / "public/manifest.webmanifest", FE / "package.json"
BLOB = FE / "src/components/voice/BlobMascot.tsx"
CONTRACTS, ADD = ROOT / "docs/CONTRACTS.md", ROOT / "docs/F7.md"

def die(msg: str) -> None:
    raise SystemExit(f"apply_f7: {msg}")

def patch_app(src: str) -> str:
    if "<AssistantPanel />" not in src or 'path="/you"' not in src:
        die("F6 not applied (no <AssistantPanel /> or /you route in App.tsx). Run apply_f6.py first.")
    eager = 'import PersonalV3 from "./features/v3/PersonalV3";\n'
    lazy_line = 'const PersonalV3 = lazy(() => import("./features/v3/PersonalV3"));\n'
    if lazy_line not in src:
        if eager not in src:
            die("PersonalV3 import not found; make it `const PersonalV3 = lazy(() => import(\"./features/v3/PersonalV3\"));` manually.")
        if not re.search(r'import\s*\{[^}]*\blazy\b[^}]*\}\s*from\s*"react"', src):
            die('App.tsx does not import `lazy` from "react"; add it, then re-run.')
        src = src.replace(eager, "")
        anchor = 'const CookPage = lazy(() => import("./features/cook/CookPage"));\n'
        if anchor in src:
            src = src.replace(anchor, anchor + lazy_line, 1)
        else:
            last = list(re.finditer(r'^import [^\n]*\n', src, flags=re.M))[-1]
            src = src[:last.end()] + lazy_line + src[last.end():]
    if "openVoice(" not in src:
        src, n1 = re.subn(r'onClick=\{\(\)\s*=>\s*setVoice\("general"\)\}', 'onClick={() => openVoice("general")}', src)
        src, n2 = re.subn(r'value=\{\{\s*open:\s*\(c\)\s*=>\s*setVoice\(c \?\? "general"\)\s*\}\}', "value={{ open: openVoice }}", src)
        anchor = "    const pending = today.data?.pending_followups.length ?? 0;\n"
        if n1 != 1 or n2 != 1 or src.count(anchor) != 1:
            die('voice entry anchors not found (mic-fab onClick / VoiceCtx value / `const pending`). Route both to '
                'openVoiceLounge() when RUNTIME_ENABLED manually (see HANDOFF-F7 §Voice entry).')
        src = src.replace(anchor, anchor + '  const openVoice = (c?: string) => (RUNTIME_ENABLED ? openVoiceLounge(c) : setVoice(c ?? "general"));\n')
        imports = ['import { openVoiceLounge } from "./lib/voice/openLounge";']
        if not re.search(r'import\s*\{[^}]*\bRUNTIME_ENABLED\b[^}]*\}\s*from', src):
            imports.append('import { RUNTIME_ENABLED } from "./lib/runtime/flags";')
        src = "\n".join(imports) + "\n" + src
    return src

def patch_main(src: str) -> str:
    anchor = 'import "./styles/global.css";\n'
    if 'import "./styles/f7.css";' in src:
        return src
    if src.count(anchor) != 1:
        die('main.tsx: `import "./styles/global.css";` not found; add `import "./styles/f7.css";` and '
            '`import "./lib/pwa/earlyDeepLink";` after the global stylesheet manually.')
    return src.replace(anchor, anchor + 'import "./styles/f7.css";\nimport "./lib/pwa/earlyDeepLink";\n')

VITE_BUILD = '''build: {
    chunkSizeWarningLimit: 500,
    rollupOptions: {
      output: {
        // F7: stable vendor chunks (cached across deploys); app code is split by the lazy() routes.
        manualChunks(id: string) {
          if (!id.includes("node_modules")) return undefined;
          if (/[\\\\/]node_modules[\\\\/](react|react-dom|scheduler|react-router|react-router-dom)[\\\\/]/.test(id)) return "vendor-react";
          if (id.includes("@supabase")) return "vendor-supabase";
          if (/[\\\\/]node_modules[\\\\/](framer-motion|motion-dom|motion-utils)[\\\\/]/.test(id)) return "vendor-motion";
          if (id.includes("@tanstack")) return "vendor-query";
          return undefined;
        },
      },
    },
  },'''

def patch_vite(src: str) -> str:
    if "manualChunks" in src:
        return src
    new, n = re.subn(r"build:\s*\{\s*chunkSizeWarningLimit:\s*1200\s*\},", lambda _m: VITE_BUILD, src)
    if n != 1:
        die("vite.config.ts: `build: { chunkSizeWarningLimit: 1200 },` not found; merge the build block from HANDOFF-F7 manually.")
    return new

def patch_html(src: str) -> str:
    adds = []
    if 'name="description"' not in src:
        adds.append('    <meta name="description" content="Your goal-aware food companion — at restaurants and at home." />')
    if 'name="mobile-web-app-capable"' not in src:
        adds.append('    <meta name="mobile-web-app-capable" content="yes" />')
    if not adds:
        return src
    m = re.search(r'^[ \t]*<meta name="theme-color"[^>]*>\n', src, flags=re.M)
    if not m:
        die("index.html: theme-color meta not found; add the description / mobile-web-app-capable metas manually.")
    return src[:m.end()] + "\n".join(adds) + "\n" + src[m.end():]

def patch_manifest(src: str) -> str:
    data = json.loads(src)
    if data.get("id") and data.get("lang"):
        return src
    out = {}
    for k, v in data.items():
        out[k] = v
        if k == "name":
            out.setdefault("id", "/")
    out.setdefault("id", "/")
    out.setdefault("lang", "en")
    return json.dumps(out, indent=2, ensure_ascii=False) + "\n"

def patch_pkg(src: str) -> str:
    data = json.loads(src)
    scripts = data.setdefault("scripts", {})
    want = {"test:f7": "node --test tests/f7.test.mjs", "release:check": "node scripts/f7_release_check.mjs"}
    if all(scripts.get(k) == v for k, v in want.items()):
        return src
    scripts.update(want)
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"

def patch_contracts(body: str, add: str) -> str:
    out, skip = [], False
    for line in body.splitlines(keepends=True):
        if line.startswith("## "):
            skip = line.startswith("## 20. F7 ")
        if not skip:
            out.append(line)
    return "".join(out).rstrip() + "\n\n" + add.strip() + "\n"

def blob_unused() -> bool:
    if not BLOB.exists():
        return False
    for p in (FE / "src").rglob("*.tsx"):
        if p != BLOB and "BlobMascot" in p.read_text(encoding="utf-8"):
            return False
    return True

def main(check: bool) -> None:
    for p in (APP, MAIN, VITE, HTML, MANIFEST, PKG, CONTRACTS, ADD, FE / "public/sw-deeplink.js", FE / "src/features/v3/LoungeView.tsx"):
        if not p.exists():
            die(f"{p.relative_to(ROOT)} missing (extract the F7 zip at the repo root first).")
    plan = {APP: patch_app, MAIN: patch_main, VITE: patch_vite, HTML: patch_html, MANIFEST: patch_manifest, PKG: patch_pkg}
    before = {p: p.read_text(encoding="utf-8") for p in plan}
    after = {p: fn(before[p]) for p, fn in plan.items()}          # all anchors checked before any write
    before[CONTRACTS] = CONTRACTS.read_text(encoding="utf-8")
    after[CONTRACTS] = patch_contracts(before[CONTRACTS], ADD.read_text(encoding="utf-8"))
    changed = [str(p.relative_to(ROOT)) for p in after if before[p] != after[p]]
    drop = blob_unused()
    if drop:
        changed.append(f"{BLOB.relative_to(ROOT)} (deleted)")
    if not check:
        for p in after:
            if before[p] != after[p]:
                p.write_text(after[p], encoding="utf-8")
        if drop:
            BLOB.unlink()
    print(("Would change: " if check else "Changed: ") + (", ".join(changed) or "nothing (already applied)"))

if __name__ == "__main__":
    main("--check" in sys.argv[1:])
