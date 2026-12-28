"""Run every B0 spike and write spikes/out/FACTS.md (facts table + decisions + errors) and summary.json.

  cd backend && python -m spikes.run_all                       # all spikes, synthetic menus
  python -m spikes.run_all --only chat,clef                    # a subset
  python -m spikes.run_all --images menu1.jpg menu2.jpg        # real menu photos for docai + gemma_menu
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import sys
from datetime import datetime, timezone

from spikes._common import OUT, Report, default_args, execute, load_config

ORDER = ["chat", "clef", "embeddings", "tts_stream", "stt_stream", "docai", "gemma_menu", "managed_agents"]


def cell(value: object) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text.replace("|", "\\|").replace("\n", " ")


def facts_markdown(reports: list[Report]) -> str:
    lines = [f"# B0 facts — generated {datetime.now(timezone.utc).isoformat(timespec='seconds')}", "",
             "Status: measured = observed live · documented = from the official SDK API definition · unknown = "
             "not determinable · failed = call failed (see Errors).", "",
             "| Spike | Capability | Exact id / param | Value | Source | Status |", "|---|---|---|---|---|---|"]
    for r in reports:
        for f in r.facts:
            note = f" ({f.note})" if f.note else ""
            lines.append(f"| {r.name} | {cell(f.capability)} | {cell(f.param)} | {cell(f.value)}{cell(note)} | "
                         f"{cell(f.source)} | {f.status} |")
    lines += ["", "## Decisions", "", "| Decision | Verdict | Rule | Evidence |", "|---|---|---|---|"]
    for r in reports:
        for key, d in r.decisions.items():
            lines.append(f"| {key} | **{d['verdict']}** | {cell(d['rule'])} | {cell(d['evidence'])} |")
    errors = [(r.name, e) for r in reports for e in r.errors]
    if errors:
        lines += ["", "## Errors", ""] + [f"- **{n}** · {e['step']}: {cell(e['error'])}" for n, e in errors]
    return "\n".join(lines) + "\n"


async def main(args: argparse.Namespace) -> int:
    names = [n.strip() for n in (args.only or ",".join(ORDER)).split(",") if n.strip()]
    names = [n for n in names if n not in {s.strip() for s in (args.skip or "").split(",")}]
    unknown = [n for n in names if n not in ORDER]
    if unknown:
        print(f"unknown spikes: {unknown}; choose from {ORDER}")
        return 2
    cfg = load_config()
    reports = []
    for name in names:
        module = importlib.import_module(f"spikes.{name}")
        spike_args = default_args(getattr(module, "add_args", None), images=args.images,
                                  custom_api_host=args.custom_api_host)
        print(f"\n>>> {name}", flush=True)
        report = await execute(name, module.run, spike_args, cfg)
        report.print()
        reports.append(report)
        if any("NetworkBlocked" in e["error"] for e in report.errors):
            print("\nA network proxy is blocking Sarvam; stopping. Run from a network that allows *.sarvam.ai.")
            break
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "FACTS.md").write_text(facts_markdown(reports), encoding="utf-8")
    (OUT / "summary.json").write_text(json.dumps(
        {r.name: {"facts": len(r.facts), "errors": [e["step"] for e in r.errors], "decisions": r.decisions}
         for r in reports}, indent=2, default=str), encoding="utf-8")
    print(f"\nwrote {OUT / 'FACTS.md'} and per-spike JSON in {OUT}")
    return 1 if any(r.errors for r in reports) else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="python -m spikes.run_all")
    ap.add_argument("--only", help=f"comma list from {ORDER}")
    ap.add_argument("--skip", help="comma list to skip")
    ap.add_argument("--images", nargs="+", help="real menu photos for docai and gemma_menu")
    ap.add_argument("--custom-api-host", help="public host of spikes.agent_tool_server (managed_agents)")
    sys.exit(asyncio.run(main(ap.parse_args())))
