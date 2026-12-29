"""Wire F6 into an F1–F5 checkout (idempotent). Run from the repo root after extracting the F6 zip:
    python scripts/apply_f6.py [--check]
- frontend/src/App.tsx: imports AssistantPanel + PersonalV3; mounts <AssistantPanel /> right after <VoiceLounge />;
  adds <Route path="/you" element={<PersonalV3 />} /> after the /today route.
- frontend/src/lib/voice/useVoiceSession.ts (F5): the `start` frames carry the picked voice_id, and an open
  lounge re-sends `start` when the voice changes.
- docs/CONTRACTS.md: replaces any earlier §19 with docs/contracts/F6.md.
- frontend/.env.example (if present): adds VITE_SIGNATURE_VOICE_ID / VITE_SIGNATURE_VOICE_LABEL (empty).
Stops with a message (and changes nothing) if F5 is not applied or an anchor is not found."""
from __future__ import annotations
import re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "frontend/src/App.tsx"
VS = ROOT / "frontend/src/lib/voice/useVoiceSession.ts"
CONTRACTS = ROOT / "docs/CONTRACTS.md"
ADD = ROOT / "docs/F6.md"
ENVX = ROOT / "frontend/.env.example"
IMPORTS = ['import AssistantPanel from "./features/v3/AssistantPanel";', 'import PersonalV3 from "./features/v3/PersonalV3";']

def die(msg: str) -> None:
    raise SystemExit(f"apply_f6: {msg}")

def patch_app(src: str) -> str:
    if "<VoiceLounge />" not in src:
        die("F5 not applied (no <VoiceLounge /> in App.tsx). Run apply_f5.py first.")
    if "<AssistantPanel />" not in src:
        src, n = re.subn(r"^(\s*)<VoiceLounge />", r"\g<0>\n\1<AssistantPanel />", src, count=1, flags=re.M)
        if n != 1:
            die("could not place <AssistantPanel />; mount it after <VoiceLounge /> manually.")
    if 'path="/you"' not in src:
        src, n = re.subn(r'^(\s*)(<Route\s+path="/today"[^\n]*\n)', r'\1\2\1<Route path="/you" element={<PersonalV3 />} />\n',
                         src, count=1, flags=re.M)
        if n != 1:
            die('no <Route path="/today" …> line found; add <Route path="/you" element={<PersonalV3 />} /> manually.')
    for imp in reversed(IMPORTS):
        if imp not in src:
            src = imp + "\n" + src
    return src

VS_IMPORT = 'import { currentVoice, VOICE_EVENT } from "../personal/voicePrefs";'
VS_HELPER = ('\n/** F6: the voice picked on /you (device setting) rides on every `start`; Automatic sends none. */\n'
             'const voiceField = (): { voice_id?: string } => { const v = currentVoice(); return v ? { voice_id: v } : {}; };\n')
VS_EFFECT = ('  // F6: picking a voice while the lounge is open re-sends `start` (same conversation) so the next reply uses it.\n'
             '  useEffect(() => {\n'
             '    const onVoice = () => { send({ type: "start", language: lang.current, sample_rate: 16000, ...voiceField(),\n'
             '      ...(conv.current ? { conversation_id: conv.current } : {}) }); };\n'
             '    window.addEventListener(VOICE_EVENT, onVoice);\n'
             '    return () => window.removeEventListener(VOICE_EVENT, onVoice);\n'
             '  }, []);\n\n')

def patch_voice(src: str) -> str:
    if "voiceField" in src:
        return src
    a = 'w.send(JSON.stringify({ type: "start", language: lang.current, sample_rate: 16000,'
    b = 'send({ type: "start", language: code, sample_rate: 16000,'
    c = 'const ENV = import.meta.env as Record<string, string | undefined>;\n'
    d = '  useEffect(() => () => {'
    for anchor in (a, b, c, d):
        if src.count(anchor) != 1:
            die(f"useVoiceSession.ts anchor not found exactly once: {anchor!r}. Add voice_id to the start frames manually (see HANDOFF-F6).")
    m = re.search(r'^} from "\./protocol";\n', src, flags=re.M)
    if not m:
        die("useVoiceSession.ts: protocol import not found.")
    src = src[:m.end()] + VS_IMPORT + "\n" + src[m.end():]
    src = src.replace(a, a + " ...voiceField(),").replace(b, b + " ...voiceField(),")
    src = src.replace(c, c + VS_HELPER).replace(d, VS_EFFECT + d)
    return src

def patch_contracts(body: str, add: str) -> str:
    out, skip = [], False
    for line in body.splitlines(keepends=True):
        if line.startswith("## "):
            skip = line.startswith("## 19. F6 ")
        if not skip:
            out.append(line)
    return "".join(out).rstrip() + "\n\n" + add.strip() + "\n"

def patch_env(src: str) -> str:
    if "VITE_SIGNATURE_VOICE_ID" in src:
        return src
    return src.rstrip("\n") + ("\n" if src else "") + ("# F6: Content Studio signature voice (Bulbul persona id) shown first in the voice picker; empty = not shown\n"
                                                       "VITE_SIGNATURE_VOICE_ID=\nVITE_SIGNATURE_VOICE_LABEL=\n")

def main(check: bool) -> None:
    files = {APP: patch_app, VS: patch_voice}
    if not VS.exists():
        die("frontend/src/lib/voice/useVoiceSession.ts missing — apply F5 first.")
    before = {p: p.read_text(encoding="utf-8") for p in files}
    after = {p: fn(before[p]) for p, fn in files.items()}           # all anchors checked before any write
    c0 = CONTRACTS.read_text(encoding="utf-8")
    c1 = patch_contracts(c0, ADD.read_text(encoding="utf-8"))
    before[CONTRACTS], after[CONTRACTS] = c0, c1
    if ENVX.exists():
        e0 = ENVX.read_text(encoding="utf-8")
        before[ENVX], after[ENVX] = e0, patch_env(e0)
    changed = [str(p.relative_to(ROOT)) for p in after if before[p] != after[p]]
    if not check:
        for p in after:
            if before[p] != after[p]:
                p.write_text(after[p], encoding="utf-8")
    print(("Would change: " if check else "Changed: ") + (", ".join(changed) or "nothing (already applied)"))

if __name__ == "__main__":
    main("--check" in sys.argv[1:])
