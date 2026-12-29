"""Plan one voice turn (B7) — synchronous, runs in a worker thread of the WS gateway.

    utterance → language (stt | lid | script | session) → Latin transliteration for routing
      → pending confirm?  "yes" resumes the parked confirm_write task; "no" cancels it
      → pending clarify?  "yes" runs the read-back route; "no" asks again
      → referents (the second one, log it, make it half, actually lunch)  → router (B4 heuristics/Decisions)
      → low confidence?   read-back + ONE clarifying question (state in working.pending_clarify)
      → `voice_turn` task (+ `ack` event committed with the task row)
Every branch produces a durable `voice_turn` task (even "Okay, cancelled."), so captions, replies, memory and
the latency trace follow one path and a reconnecting client can replay any turn.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.assistant.prompts import ack_for
from app.assistant.router import Route, Router
from app.db.repos.memory import MemoryRepo
from app.db.repos.tasks import TaskRepo
from app.domain.contracts import EventType
from app.tasks.runner import TaskRunner, cancel_task, resume_task
from app.voice import lang as L
from app.voice import referents
from app.voice.acks import ACK_TEXTS
from app.voice.voices import speaker_for

log = logging.getLogger("biteme.voice")

WRITE_TOOLS = {"confirm_log", "choose_dish", "delete_meal", "update_goal", "set_quiet_hours", "answer_followup",
               "dismiss_followup", "undo", "remember_preference", "forget_preference", "set_location",
               "delete_history", "delete_account_data"}


def _f(name: str, default: str) -> float:
    return float(os.environ.get(name, default))


def thresholds() -> dict[str, float]:
    return {"stt_min": _f("BITEME_VOICE_MIN_STT_CONF", "0.6"),        # below → read back anything
            "stt_write": _f("BITEME_VOICE_WRITE_STT_CONF", "0.8"),    # below → read back before a write
            "route_min": _f("BITEME_VOICE_MIN_ROUTE_CONF", "0.6")}    # Decisions API choice below → read back


@dataclass
class Plan:
    task: dict
    start_seq: int
    language: str
    language_source: str
    text_en: str | None
    route: dict
    highlight: str | None = None
    ack_clip_id: str | None = None
    kind: str = "new"                    # new | resume
    notes: list[str] = field(default_factory=list)


def conversation(c, user_id: UUID, conversation_id: str | None, language: str) -> dict:
    if conversation_id:
        row = c.execute("""select * from public.conversation_state where id = %s and user_id = %s
                             and channel = 'voice' and expires_at > now()""", (conversation_id, user_id)).fetchone()
        if row:
            return row
    return MemoryRepo(c).get_or_create_conversation(user_id, "voice", language)


def _draft_loader(c, user_id):
    def load(draft_id: str) -> dict | None:
        try:
            tid = UUID(str(draft_id))
        except ValueError:
            return None
        t = TaskRepo(c).get(tid, user_id)
        if t is None or t["kind"] != "log_draft" or t["status"] != "succeeded":
            return None
        p = c.execute("select output from public.ai_task_steps where task_id = %s and name = 'parse'",
                      (tid,)).fetchone()
        parse = (p or {}).get("output") or {}
        card = (t["result"] or {}).get("card") or {}
        return {"parts": parse.get("parts") or [], "slot": card.get("slot") or parse.get("slot"),
                "local_date": card.get("local_date") or parse.get("local_date"), "text": (t["input"] or {}).get("text")}
    return load


def _say(intent: str, text: str, *, localized: bool = False, patch: dict | None = None) -> Route:
    hints: dict[str, Any] = {"localized": localized}
    if patch:
        hints["working_patch"] = patch
    return Route(intent, 1.0, "voice", fast=True, reply=text, hints=hints)


def _readback(text: str, language: str, translator) -> tuple[str, bool]:
    q = "Did I get that right?"
    if not language.startswith("en") and translator is not None:
        try:
            return f"“{text}” — {translator.translate(q, 'en-IN', language)}", True
        except Exception:                                     # noqa: BLE001
            pass
    return f"I heard “{text}” — {q.lower()}", language.startswith("en")


def low_confidence(route: Route, stt_conf: float | None, text: str) -> str | None:
    th = thresholds()
    if len(text.strip()) < 2:
        return "empty"
    if stt_conf is not None and stt_conf < th["stt_min"]:
        return "stt"
    if stt_conf is not None and route.fast and route.tool in WRITE_TOOLS and stt_conf < th["stt_write"]:
        return "stt_write"
    if route.source == "decisions" and route.confidence < th["route_min"]:
        return "router"
    return None


def plan_turn(rt, user_id: UUID, *, conversation_id: str | None, text: str, stt_language: str | None,
              stt_confidence: float | None, session_language: str, voice_id: str | None,
              idempotency_key: str | None) -> Plan:
    svc = rt.services
    translator = svc.get("translator")
    rtr: Router = svc.get("router") or Router()
    text = (text or "").strip()
    language, src = L.detect(text, stt_language=stt_language, translator=translator, fallback=session_language)
    text_en = None
    # Keep dish names exactly as spoken for English/romanised input (for example, "daal").
    # For Indic scripts, transliterate only; translating to a different dish name changes search intent.
    if not language.startswith("en") and translator is not None and text and hasattr(translator, "transliterate"):
        try:
            text_en = translator.transliterate(text, language, "en-IN")
        except Exception as e:                                # noqa: BLE001 — model can still read Indic
            log.info("transliteration failed (%s): %s", language, e)
    route_text = text_en or text
    notes: list[str] = []
    highlight = None
    with rt.factory() as c:
        conv = conversation(c, user_id, conversation_id, language)
        conv_id = str(conv["id"])
        working = dict(conv["working"] or {})
        mem = MemoryRepo(c)
        yn = referents.yes_no(route_text, text)
        route: Route | None = None

        pc = working.get("pending_confirm")
        if pc:
            mem.update_working(conv_id, user_id, patch={"pending_confirm": None})
            tid = UUID(pc["task_id"])
            if yn == "yes":
                row = resume_task(c, tid, user_id, {"confirmed": True})
                if row is not None:
                    seq = c.execute("select coalesce(max(seq), 0) s from public.ai_task_events where task_id = %s",
                                    (tid,)).fetchone()["s"]
                    c.commit()
                    return Plan(row, seq, language, src, text_en, (row["input"] or {}).get("route") or {},
                                kind="resume", notes=["confirmed"])
                notes.append("confirm_task_gone")
            else:
                cancel_task(c, tid, user_id)
                notes.append("confirm_cancelled")
                if yn == "no":
                    route = _say("cancel_confirm", "Okay, I won't do that.")

        pcl = working.get("pending_clarify")
        if route is None and pcl:
            mem.update_working(conv_id, user_id, patch={"pending_clarify": None})
            if yn == "yes":
                route = Route(**pcl["route"])
                text, text_en, language = pcl["text"], pcl.get("text_en"), pcl.get("language") or language
                stt_confidence = None                       # the user confirmed the words
                notes.append("clarify_confirmed")
            elif yn == "no":
                route = _say("clarify_retry", "Okay — please say it again.")
            # anything else: a fresh request; the one clarifying question has been asked

        if route is None:
            ref = referents.resolve(route_text, working, _draft_loader(c, user_id))
            if ref:
                route, extras = ref
                highlight = extras.get("highlight")
            else:
                route = rtr.route(route_text, working)
            why = low_confidence(route, stt_confidence, text)
            if why:
                rb, localized = _readback(text, language, translator)
                notes.append(f"clarify:{why}")
                route = _say("clarify", rb if why != "empty" else "Sorry, I didn't catch that — could you say it again?",
                             localized=localized,
                             patch=None if why == "empty" else
                             {"pending_clarify": {"text": text, "text_en": text_en, "language": language,
                                                  "route": route.to_json()}})

        inp = {"text": text or "…", "text_en": text_en, "conversation_id": conv_id, "language": language,
               "channel": "voice", "route": route.to_json(), "stt_confidence": stt_confidence}
        t = TaskRunner.start(c, kind="voice_turn", user_id=user_id, input=inp, idempotency_key=idempotency_key)
        ack_clip = None
        if t["created"] and route.intent not in ("smalltalk", "clarify", "clarify_retry", "cancel_confirm"):
            spk = speaker_for(language, voice_id)
            texts = ACK_TEXTS.get(language)
            data: dict[str, Any] = {"text": texts[0] if texts else ack_for(route.tool if route.fast else None)}
            if spk and texts:
                from app.voice.acks import clip_id
                ack_clip = data["audio_clip_id"] = clip_id(spk[0], spk[1], language, texts[0])
            TaskRepo(c).append_event(t["id"], EventType.ack.value, data)
        c.commit()
    return Plan(t, 0, language, src, text_en, route.to_json(), highlight, ack_clip, notes=notes)


def remember_pending_confirm(rt, user_id: UUID, conversation_id: str, task_id: str, action: str | None) -> None:
    with rt.factory() as c:
        MemoryRepo(c).update_working(conversation_id, user_id,
                                     patch={"pending_confirm": {"task_id": str(task_id), "action": action}})
        c.commit()
