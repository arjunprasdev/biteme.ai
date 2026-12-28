"""Optional menu fast path: Gemma 4 reads the menu photo on /v2/chat/completions (inline image, streamed JSON).
Compares time-to-first-item and accuracy with Document AI Extract (run spikes.docai first) and records the go/no-go
for streaming provisional items while Extract produces the authoritative list.

  cd backend && python -m spikes.gemma_menu [--images a.jpg ...]
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import statistics
from typing import Any

from spikes._common import OUT, Config, Report, cli, fmt_ms, http_client, sdk_src, summarize
from spikes._menu import MENU_SCHEMA, ground_truth, menu_images, mime, name_recall, score_items
from spikes.chat import stream_chat

NAME = "gemma_menu"
MODEL = "gemma4"
SRC = sdk_src("chat/client.py (completions_v2: gemma4, image_url data URLs only)")
ITEM = re.compile(r'\{[^{}]*"name"\s*:\s*"[^"]+"[^{}]*\}')
SYSTEM = ("You read photos of restaurant menus. Return JSON matching the schema. Copy dish names and prices exactly "
          "as printed; never invent dishes, prices or calories.")
# Adopt the fast path only if it shows the first item in at most half the Extract time and is accurate enough
# to show as provisional.
GO_SPEEDUP = 0.5
GO_RECALL = 0.8


async def run(cfg: Config, report: Report, args: argparse.Namespace) -> None:
    report.documented("Gemma 4 vision", f"model={MODEL} on POST /v2/chat/completions",
                      "content parts text + image_url (inline data:image/…;base64 only; remote URLs rejected); "
                      "reasoning off unless reasoning_effort is set", SRC)
    docai_path = OUT / "docai.json"
    extract = json.loads(docai_path.read_text())["raw"].get("extract_summary", {}) if docai_path.exists() else {}
    rows: list[dict[str, Any]] = []
    async with http_client(cfg, timeout=180) as client:
        for image in menu_images(args.images):
            with report.step(f"gemma {image.name}"):
                first_item: list[float] = []

                def on_content(ms: float, text: str, _first: list[float] = first_item) -> None:
                    if not _first and ITEM.search(text.split('"items"', 1)[-1]):
                        _first.append(round(ms, 1))

                url = f"data:{mime(image)};base64,{base64.b64encode(image.read_bytes()).decode()}"
                body = {"model": MODEL, "max_tokens": 4096, "temperature": 0.1,
                        "response_format": {"type": "json_schema", "json_schema": {
                            "name": "menu", "strict": False, "schema": MENU_SCHEMA}},
                        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": [
                            {"type": "text", "text": "Extract every menu item on this page."},
                            {"type": "image_url", "image_url": {"url": url}}]}]}
                s = await stream_chat(client, body, on_content)
                try:
                    items = json.loads(s["content"]).get("items") or []
                except (ValueError, AttributeError):
                    items = []
                row: dict[str, Any] = {"image": image.name, "ms_first_token": s["ms_first_token"],
                                       "ms_first_item": first_item[0] if first_item else None, "ms_total": s["ms_total"],
                                       "items": len(items), "usage": s["usage"]}
                truth = ground_truth(image)
                if truth:
                    row["vs_truth"] = score_items(items, truth)
                ref = extract.get(image.name)
                if ref:
                    row["extract_ms_total"] = ref["ms_total"]
                    row["recall_vs_extract"] = name_recall([n for n in ref["names"] if n], [i.get("name", "") for i in items])
                rows.append(row)
                report.raw[image.name] = {**row, "content": s["content"][:4000]}
                report.fact(f"Gemma 4 menu [{image.name}]", "first item / total / items",
                            f"{row['ms_first_item']} / {row['ms_total']} ms; {row['items']} items"
                            + (f"; vs truth names {row['vs_truth']['name_recall']}, price "
                               f"{row['vs_truth']['price_accuracy']}" if truth else "")
                            + (f"; Extract took {ref['ms_total']} ms" if ref else ""))
    if rows:
        report.fact("Gemma 4 menu", "time to first item", fmt_ms(summarize([r["ms_first_item"] for r in rows])))
    rule = (f"median Gemma first-item time ≤ {GO_SPEEDUP:.0%} of median Extract end-to-end time AND median name "
            f"recall ≥ {GO_RECALL:.0%} (vs ground truth, else vs Extract)")
    paired = [r for r in rows if r.get("extract_ms_total") and r.get("ms_first_item")]
    if not paired:
        report.decide("gemma_menu_fast_path", "undecided", rule, "run spikes.docai on the same images first")
        return
    recalls = [(r.get("vs_truth") or {}).get("name_recall", r.get("recall_vs_extract")) for r in paired]
    recalls = [x for x in recalls if x is not None]
    speed = statistics.median(r["ms_first_item"] for r in paired) / statistics.median(r["extract_ms_total"] for r in paired)
    recall = statistics.median(recalls) if recalls else 0.0
    report.decide("gemma_menu_fast_path", "go" if speed <= GO_SPEEDUP and recall >= GO_RECALL else "no-go", rule,
                  {"first_item_over_extract": round(speed, 2), "median_name_recall": recall})


def add_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--images", nargs="+", help="menu photos (default: synthetic menus with ground truth)")


if __name__ == "__main__":
    cli(NAME, run, add_args)
