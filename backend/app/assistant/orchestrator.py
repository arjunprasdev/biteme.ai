"""Orchestrator loop (v3.1 §2.6 live harness) as durable `assistant_turn` task steps.

Step list (upper bound; the loop ends early with `__stop__`):
    fast path:     open → tool_1 → reply
    orchestrated:  open → model_1 → tools_1 → … → model_6 → tools_6 → reply(best partial + clarify)

* open      — logs the user utterance (episodic), loads working memory + stated facts + today context,
              compacts older turns into `conversation_state.summary` when over the budget.
* model_i   — one chat call (sarvam-105b-conversations; planning hint → sarvam-105b), streamed as live
              `text.delta`. No tool calls → finalize (reply logged, working memory updated) and STOP.
* tools_i   — all tool calls of model_i in parallel (each = ActionExecutor call, own txn, idempotency
              key per call). Events: tool.started (live), tool.finished + card + ui.navigate (checkpoint).
              A confirm_write call parks the task in `waiting_user` with a `confirm` card; resume with
              {"confirmed": true} re-runs only this step.
* reply     — fast path: template text from the tool result (code numbers only). After 6 model steps:
              best partial + a clarifying question.

Messages are rebuilt from checkpointed outputs on every (re)run, so a resumed turn never calls a model or
tool that already succeeded. Trace per step: model, tokens, latency/ttft, tool latencies.
"""
from __future__ import annotations

import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.assistant import prompts
from app.assistant.interrupt import Interrupted, is_interrupted
from app.assistant.tools import ToolContext, ToolResult, get_tool, openai_tools
from app.db.repos.memory import MemoryRepo
from app.services.personal import memory as memory_views
from app.domain.contracts import EventType
from app.providers.resilience import ProviderError
from app.providers.sarvam_chat import PLAN_MODEL, TURN_MODEL, ChatResult, ToolCall
from app.services.reco.context import build_context
from app.tasks.runner import STOP, PermanentStepError, WaitForUser

log = logging.getLogger("biteme.assistant")

MAX_MODEL_STEPS = 6
MAX_PARALLEL_TOOLS = 4
TURN_BUDGET_S = float(os.environ.get("BITEME_TURN_BUDGET_SECONDS", "25"))
COMPACT_CHARS = int(os.environ.get("BITEME_COMPACT_CHARS", "12000"))     # ≈ 3k tokens of history
KEEP_RECENT = 8                                                         # interactions kept verbatim
PLANNING_INTENTS = {"make_it_fit", "what_if", "recommend_eat_out", "compare"}
_batch = ThreadPoolExecutor(max_workers=8, thread_name_prefix="toolbatch")


# ---------------------------------------------------------------- helpers
def _memory(ctx) -> MemoryRepo:
    return MemoryRepo(ctx.conn)


def _deadline(ctx) -> float:
    """Monotonic deadline for this turn: TURN_BUDGET_S from task creation (survives a worker restart)."""
    import datetime as _dt
    created = ctx.task.get("created_at")
    elapsed = (_dt.datetime.now(_dt.timezone.utc) - created).total_seconds() if created else 0.0
    return time.monotonic() + max(1.0, TURN_BUDGET_S - elapsed)


def _tool_ctx(ctx, call_id: str, confirmed: bool) -> ToolContext:
    mem = ctx.outputs.get("open") or {}
    return ToolContext(user_id=ctx.user_id, task_id=ctx.task_id, step_no=ctx.step_no, call_id=call_id,
                       factory=ctx._factory, executor=ctx.services["executor"],
                       locale=ctx.input.get("language") or "en-IN",
                       memory={"working": mem.get("working") or {}, "facts": mem.get("facts") or []},
                       deadline=_deadline(ctx), confirmed=confirmed,
                       channel="voice" if ctx.input.get("channel") == "voice" else "assistant")


def _history_messages(rows: list[dict]) -> list[dict]:
    msgs = []
    for r in rows:
        c = r["content"] or {}
        if r["role"] == "user" and r["kind"] == "utterance":
            msgs.append({"role": "user", "content": c.get("text", "")})
        elif r["role"] == "assistant" and r["kind"] == "reply":
            text = c.get("text", "")
            if c.get("cards"):
                text += f"\n[cards shown: {', '.join(c['cards'])}]"
            msgs.append({"role": "assistant", "content": text})
    return msgs


def _chars(msgs: list[dict]) -> int:
    return sum(len(m.get("content") or "") for m in msgs)


# ---------------------------------------------------------------- step: open
def step_open(ctx) -> dict:
    inp = ctx.input
    mem = _memory(ctx)
    conv_id = inp["conversation_id"]
    conv = ctx.conn.execute("select * from public.conversation_state where id = %s and user_id = %s",
                            (conv_id, ctx.user_id)).fetchone()
    if conv is None:
        raise PermanentStepError("conversation_not_found", str(conv_id))
    working = dict(conv["working"] or {})
    upto = int(working.get("compacted_upto") or 0)
    rows = [r for r in mem.recent_interactions(conv_id, limit=60) if r["id"] > upto]
    history = _history_messages(rows)
    summary = conv["summary"]
    compacted = False
    if _chars(history) > COMPACT_CHARS and len(rows) > KEEP_RECENT:
        old, keep = rows[:-KEEP_RECENT], rows[-KEEP_RECENT:]
        summary = _compact(ctx, summary, _history_messages(old))
        working["compacted_upto"] = old[-1]["id"]
        mem.update_working(conv_id, ctx.user_id, patch={"compacted_upto": old[-1]["id"]}, summary=summary)
        history, compacted = _history_messages(keep), True
    utt = {"text": inp["text"], "route": inp.get("route")}
    for k in ("language", "text_en", "stt_confidence", "channel"):          # B7 voice turns
        if inp.get(k) is not None:
            utt[k] = inp[k]
    mem.log_interaction(ctx.user_id, "user", "utterance", utt,
                        conversation_id=conv_id, task_id=ctx.task_id)
    facts = memory_views.orchestrator_view(ctx.conn, ctx.user_id)      # B8: v3.1 §2.5 read view
    try:
        rc = build_context(ctx.conn, ctx.user_id)
        snap = rc.snapshot()
        today = {k: snap[k] for k in ("slot", "local_date", "goal_type", "remaining_kcal", "region_key", "diet_pref",
                                      "place")}
    except Exception:                                        # noqa: BLE001 — context is a hint, not required
        today = {}
    return {"working": working, "summary": summary, "facts": facts, "history": history, "today": today,
            "compacted": compacted}


def _compact(ctx, prev_summary: str | None, msgs: list[dict]) -> str:
    """Summarise older turns (sarvam-105b). Fallback: keep the previous summary + last lines verbatim."""
    chat = ctx.services.get("chat")
    transcript = "\n".join(f"{m['role']}: {m['content']}" for m in msgs)[-COMPACT_CHARS:]
    if chat is not None:
        try:
            r = chat.complete(model=PLAN_MODEL, max_tokens=220, messages=[
                {"role": "system", "content": prompts.COMPACT},
                {"role": "user", "content": f"Previous summary: {prev_summary or '-'}\n\n{transcript}"}])
            if r.content.strip():
                return r.content.strip()[:1500]
        except Exception as e:                               # noqa: BLE001
            log.warning("compaction failed, truncating: %s", e)
    tail = " | ".join(m["content"][:80] for m in msgs[-6:])
    return ((prev_summary or "") + " | " + tail)[-1500:]


# ---------------------------------------------------------------- messages
def _system(ctx) -> str:
    o = ctx.outputs.get("open") or {}
    working = {k: v for k, v in (o.get("working") or {}).items() if k != "compacted_upto"}
    return prompts.SYSTEM.format(today=json.dumps(o.get("today") or {}), facts="; ".join(o.get("facts") or []) or "-",
                                 summary=o.get("summary") or "-") + \
        f"\nWorking memory (ids you may reuse): {json.dumps(working, default=str)[:1500]}" + \
        prompts.channel_rules(ctx.input.get("channel"), ctx.input.get("language"))


def build_messages(ctx, upto: int) -> list[dict]:
    """System + history + this turn's user text + model/tool exchanges of steps 1..upto-1 (from checkpoints)."""
    o = ctx.outputs.get("open") or {}
    msgs = [{"role": "system", "content": _system(ctx)}, *(o.get("history") or []),
            {"role": "user", "content": ctx.input["text"]}]
    gloss = ctx.input.get("text_en")
    if gloss and gloss.strip() != ctx.input["text"].strip():
        msgs[-1]["content"] += f"\n(English gloss of the user's words: {gloss})"
    hint = (ctx.input.get("route") or {}).get("intent")
    if hint and hint not in ("unknown", "smalltalk"):
        msgs[-1]["content"] += f"\n(router hint: {hint}; args hint: {json.dumps((ctx.input.get('route') or {}).get('hints', {}).get('args', {}))})"
    for i in range(1, upto):
        m = ctx.outputs.get(f"model_{i}")
        if not m:
            break
        msgs.append({"role": "assistant", "content": m.get("content") or "",
                     "tool_calls": [ToolCall(**tc).to_message() for tc in m.get("tool_calls") or []]})
        for r in (ctx.outputs.get(f"tools_{i}") or {}).get("results", []):
            tr = ToolResult(**{k: v for k, v in r.items() if k in ToolResult.__dataclass_fields__})
            msgs.append({"role": "tool", "tool_call_id": r["call_id"], "content": tr.for_model()})
    return msgs


# ---------------------------------------------------------------- finalize (reply + memory)
def _all_results(ctx) -> list[dict]:
    out = []
    for name, v in ctx.outputs.items():
        if (name.startswith("tools_") or name.startswith("tool_")) and v:
            out.extend(v.get("results", []))
    return out


def _working_patch(results: list[dict]) -> dict:
    patch: dict[str, Any] = {}
    for r in results:
        if not r.get("ok"):
            continue
        d = r.get("data") or {}
        if r["tool"] == "recommend_meals" and (card := d.get("card")):
            patch["last_reco"] = {"session_id": card.get("session_id"),
                                  "items": [{"rank": i["rank"], "title": i["title"], "reco_item_id": i.get("reco_item_id")}
                                            for i in card.get("items", [])][:8]}
        if r["tool"] == "draft_log" and d.get("draft_id"):
            patch["open_draft_id"] = d["draft_id"]
        if r["tool"] == "confirm_log":
            patch["open_draft_id"] = None
            patch["last_meal_id"] = d.get("meal_id")
        if r.get("action_id"):
            patch["last_action_id"] = r["action_id"]
    return patch


def finalize(ctx, text: str, *, streamed: bool, extra: dict | None = None) -> dict:
    if not streamed and text:
        ctx.emit(EventType.text_delta, {"text": text})
    results = _all_results(ctx)
    cards = [c.get("card") for r in results for c in r.get("cards", [])]
    mem = _memory(ctx)
    conv_id = ctx.input["conversation_id"]
    mem.log_interaction(ctx.user_id, "assistant", "reply", {"text": text, "cards": cards},
                        conversation_id=conv_id, task_id=ctx.task_id)
    patch = _working_patch(results)
    route = ctx.input.get("route") or {}
    hp = (route.get("hints") or {}).get("working_patch")       # B7: voice referents / clarify state
    if hp and (not route.get("tool") or any(r.get("ok") for r in results)):
        patch.update(hp)
    mem.update_working(conv_id, ctx.user_id, patch=patch)
    return {STOP: True, "text": text, **(extra or {})}


# ---------------------------------------------------------------- tool execution
def run_calls(ctx, calls: list[dict], confirmed: bool) -> dict:
    """Run tool calls in parallel; emit tool.started live; checkpoint the rest."""
    calls = calls[:MAX_PARALLEL_TOOLS]
    for c in calls:
        ctx.emit_live(EventType.tool_started, {"tool": c["name"], "call_id": c["id"]})

    def one(c: dict) -> ToolResult:
        t = get_tool(c["name"])
        if t is None:
            return ToolResult(c["name"], c["id"], ok=False,
                              error={"code": "unknown_tool", "message": f"no tool '{c['name']}'", "retryable": False})
        if "_unparsed" in (c.get("arguments") or {}):
            return ToolResult(c["name"], c["id"], ok=False,
                              error={"code": "bad_arguments", "message": "arguments were not valid JSON",
                                     "retryable": False})
        return t.run(_tool_ctx(ctx, c["id"], confirmed), c.get("arguments") or {})

    results = list(_batch.map(one, calls)) if len(calls) > 1 else [one(c) for c in calls]
    pending = [r for r in results if r.needs_confirmation]
    for r in results:
        ctx.emit(EventType.tool_finished, {"tool": r.tool, "call_id": r.call_id, "ok": r.ok})
        for card in r.cards:
            ctx.emit(EventType.card, {"card": card})
        for ui in r.ui:
            screen = ui.get("screen") or ("camera" if ui.get("type") == "open_camera" else None)
            ctx.emit(EventType.ui_navigate, {"screen": screen, "params": ui.get("params") or {}})
        _memory(ctx).log_interaction(ctx.user_id, "tool", "tool_call",
                                     {"tool": r.tool, "call_id": r.call_id, "ok": r.ok, "error": r.error,
                                      "latency_ms": r.latency_ms},
                                     conversation_id=ctx.input["conversation_id"], task_id=ctx.task_id)
    out = {"results": [r.to_json() for r in results],
           "trace": [{"tool": r.tool, "ok": r.ok, "latency_ms": r.latency_ms} for r in results]}
    if pending and not confirmed:
        p = pending[0].needs_confirmation
        card = {"card": "confirm", "task_id": str(ctx.task_id), "action": p["action"], "prompt": p["prompt"],
                "args": p.get("args") or {}}
        raise WaitForUser("needs_confirmation", card=card, output=out)
    return out


def localize(ctx, text: str) -> str:
    """B7: template replies are English; voice/text turns in another language get them via Sarvam Translate
    (numerals kept international, so computed numbers are unchanged). Failure → English (never blocks)."""
    lang = ctx.input.get("language") or "en-IN"
    hints = (ctx.input.get("route") or {}).get("hints") or {}
    tr = ctx.services.get("translator")
    if not text or lang.startswith("en") or hints.get("localized") or tr is None:
        return text
    try:
        return tr.translate(text, "en-IN", lang) or text
    except Exception as e:                                   # noqa: BLE001
        log.warning("reply translation to %s failed, speaking English: %s", lang, e)
        return text


# ---------------------------------------------------------------- steps: fast path
def step_fast_tool(ctx) -> dict:
    r = ctx.input["route"]
    return run_calls(ctx, [{"id": "fast_1", "name": r["tool"], "arguments": r.get("args") or {}}],
                     bool(ctx.input.get("confirmed")))


def step_fast_reply(ctx) -> dict:
    r = ctx.input["route"]
    if not r.get("tool"):
        return finalize(ctx, localize(ctx, r.get("reply") or "Happy to help!"), streamed=False)
    res = (ctx.outputs.get("tool_1") or {}).get("results") or [{}]
    x = res[0]
    if ctx.input.get("channel") == "voice":
        text = prompts.voice_reply(r["tool"], x.get("ok", False), x.get("data"), x.get("error"),
                                   x.get("needs_confirmation"), hints=r.get("hints") or {})
    else:
        text = prompts.template_reply(r["tool"], x.get("ok", False), x.get("data"), x.get("error"),
                                      x.get("needs_confirmation"))
    return finalize(ctx, localize(ctx, text), streamed=False)


# ---------------------------------------------------------------- steps: orchestrated
def make_model_step(i: int):
    def step(ctx) -> dict:
        chat = ctx.services.get("chat")
        intent = (ctx.input.get("route") or {}).get("intent")
        if chat is None:
            return finalize(ctx, "I can't reach my thinking model right now. Try a direct ask like "
                                 "“what should I eat for dinner”, “log 2 idli” or “how much protein is left”.",
                            streamed=False, extra={"degraded": True})
        model = PLAN_MODEL if (i == 1 and intent in PLANNING_INTENTS) else TURN_MODEL
        streamed = []
        if is_interrupted(ctx.task_id):                      # B7 barge-in before this model call
            return finalize(ctx, "", streamed=True, extra={"interrupted": True})

        def on_delta(t: str) -> None:
            if is_interrupted(ctx.task_id):
                raise Interrupted()
            streamed.append(t)
            ctx.emit_live(EventType.text_delta, {"text": t})
        t0 = time.perf_counter()
        try:
            res: ChatResult = chat.complete(model=model, messages=build_messages(ctx, i), tools=openai_tools(),
                                            on_delta=on_delta, max_tokens=500)
        except Interrupted:
            return finalize(ctx, "".join(streamed), streamed=True, extra={"interrupted": True})
        except ProviderError as e:
            log.warning("model step %s degraded: %s", i, e)
            return finalize(ctx, "I'm having trouble thinking right now — your request is saved; try again in a "
                                 "moment or ask directly (e.g. “what should I eat for dinner”).",
                            streamed=False, extra={"degraded": True, "error": str(e)})
        trace = {"step": f"model_{i}", "model": res.model or model, "usage": res.usage,
                 "latency_ms": round(res.latency_ms or (time.perf_counter() - t0) * 1000, 1),
                 "ttft_ms": res.ttft_ms and round(res.ttft_ms, 1)}
        log.info("trace task=%s %s", ctx.task_id, trace)
        out = {"content": res.content, "trace": trace,
               "tool_calls": [{"id": tc.id, "name": tc.name, "arguments": tc.arguments,
                               "raw_arguments": tc.raw_arguments} for tc in res.tool_calls]}
        if not res.tool_calls:
            return {**finalize(ctx, res.content.strip() or "Done.", streamed=bool(streamed)), **out}
        return out
    return step


def make_tools_step(i: int):
    def step(ctx) -> dict:
        m = ctx.outputs.get(f"model_{i}") or {}
        return run_calls(ctx, m.get("tool_calls") or [], bool(ctx.input.get("confirmed")))
    return step


def step_partial_reply(ctx) -> dict:
    """Max model steps reached: best partial from the last successful tool + a clarifying question."""
    last = None
    for r in reversed(_all_results(ctx)):
        if r.get("ok"):
            last = r
            break
    text = prompts.template_reply(last["tool"], True, last.get("data")) if last else "I couldn't finish that."
    return finalize(ctx, text + " Want me to narrow it down — which part matters most?", streamed=False,
                    extra={"partial": True})


def collect_result(inp: dict, outputs: dict) -> dict:
    cards, trace = [], []
    for name, v in outputs.items():
        if not v:
            continue
        if name.startswith("tool"):
            cards += [c for r in v.get("results", []) for c in r.get("cards", [])]
            trace += v.get("trace", [])
        if name.startswith("model_") and v.get("trace"):
            trace.append(v["trace"])
    final = next((v for v in outputs.values() if isinstance(v, dict) and v.get(STOP)), {})
    return {"text": final.get("text", ""), "cards": cards, "route": inp.get("route"),
            "conversation_id": inp.get("conversation_id"), "trace": trace,
            "degraded": bool(final.get("degraded")), "partial": bool(final.get("partial")),
            "interrupted": bool(final.get("interrupted")), "language": inp.get("language")}
