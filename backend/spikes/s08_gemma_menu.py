"""B0 · s08 (optional) — Gemma 4 image read of a menu as a provisional fast path vs Document AI Extract.

POST /v2/chat/completions, model gemma4, OpenAI-style image content part (data URL).
Doc: https://docs.sarvam.ai/api/token-factory/chat-completions  (image-part format to confirm on gemma4 page)

Go rule: adopt only if p50 latency ≤ 40% of Extract submit→terminal AND item-name overlap ≥ 0.8.

Run:  python s08_gemma_menu.py   (after s06, to compare)
"""
from __future__ import annotations

import base64
import json
import re
import time

from _common import RESULTS, SAMPLES, SpikeResult, client, pct, trim

DOC = "https://docs.sarvam.ai/api/token-factory/chat-completions"
PROMPT = ("List every dish or drink on this menu as JSON: {\"items\":[{\"name\":\"...\",\"price\":number|null}]}. "
          "Keep names as printed. Output JSON only.")


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9\u0900-\u097f ]", "", s.lower()).strip()


def main() -> None:
    res = SpikeResult("s08_gemma_menu")
    menus = sorted(SAMPLES.glob("menu_*.png"))
    extract = json.loads((RESULTS / "s06_docai_menu.json").read_text()) if (RESULTS / "s06_docai_menu.json").exists() else {}
    lat = []
    with client() as c:
        for p in menus:
            b64 = base64.b64encode(p.read_bytes()).decode()
            body = {"model": "gemma4", "max_tokens": 1200,
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": PROMPT},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}]}]}
            try:
                t0 = time.perf_counter()
                r = c.post("/v2/chat/completions", json=body); r.raise_for_status()
                ms = (time.perf_counter() - t0) * 1000; lat.append(ms)
                txt = r.json()["choices"][0]["message"]["content"] or ""
                m = re.search(r"\{.*\}", txt, re.S)
                items = json.loads(m.group(0)).get("items", []) if m else []
                g = {norm(i.get("name", "")) for i in items}
                ex = None
                for k, v in (extract.get("raw") or {}).items():
                    if k.startswith(p.stem) and isinstance(v, dict) and isinstance(v.get("result"), dict):
                        ex = {norm(i.get("name", "")) for i in v["result"].get("items", [])}
                overlap = round(len(g & ex) / len(ex), 2) if ex else None
                res.raw[p.stem] = {"ms": ms, "items": trim(items, 1500)}
                res.fact("gemma4 menu", f"{p.stem} items / overlap with Extract", f"{len(items)} / {overlap}", DOC,
                         note=f"{ms:.0f} ms")
            except Exception as e:
                res.error(p.name, e)
    res.fact("gemma4 menu", "latency p50 ms", pct(lat, 50), DOC)
    res.save()


if __name__ == "__main__":
    main()
