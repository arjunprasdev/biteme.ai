"""One Voice Lounge connection (B7): `WS /api/voice/stream`.

Client → server
  text   {"type":"start", "language"?: "auto"|"hi-IN"…, "voice_id"?, "conversation_id"?, "sample_rate"?: 16000}
  binary PCM linear16 mono frames at sample_rate (8000/16000) — opus is not accepted (no decoder in the stack)
  text   {"type":"end_of_speech"}        client VAD says the user stopped (manual endpointing; optional)
  text   {"type":"barge_in"}             user started talking over the reply
  text   {"type":"text","text":…, "language"?}   typed / text-injected utterance (same path as speech)
  text   {"type":"confirm","confirmed":bool}     tap on the confirm card (same as saying yes/no)
  text   {"type":"ping"} · {"type":"stop"}
Server → client
  text   envelopes (CONTRACTS §4.1): stored task events of each turn (ack, card, text.delta, tool.*, ui.*,
         waiting_user, task.*), plus voice-only events with seq=null: voice.ready, caption.partial,
         caption.final, tts.start, tts.end, ui.highlight, voice.trace, voice.error
  binary audio of the utterance announced by the preceding tts.start (format in tts.start)

Per turn: STT final → plan (thread) → task row + ack committed → turn runs inline (thread) → events are polled
(BITEME_VOICE_POLL_MS) and forwarded; text.delta is cut into sentences and spoken in order; if nothing has
started speaking after BITEME_VOICE_ACK_AFTER_MS the pre-rendered ack clip plays. Barge-in (explicit, or a
new partial transcript while speaking) cancels playback + queued speech and interrupts the model stream; the
task keeps everything already checkpointed. A new final transcript always supersedes the previous turn.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import numpy as np

from app.core import obs, ratelimit
from app.assistant.interrupt import interrupt
from app.db.repos.memory import MemoryRepo
from app.db.repos.tasks import TaskRepo
from app.domain.contracts import EventEnvelope, EventType
from app.voice import lang as L
from app.voice import turns
from app.voice.speech import SentenceChunker
from app.voice.voices import speaker_for

log = logging.getLogger("biteme.voice")
TERMINAL = {"succeeded", "partially_succeeded", "failed", "cancelled"}
CARD_TEXT_KEYS = ("headline", "prompt", "label", "diet_note")


def _ms(a: float | None, b: float | None) -> float | None:
    return round((a - b) * 1000, 1) if a is not None and b is not None else None


@dataclass
class VoiceSettings:
    ack_after_ms: float = float(os.environ.get("BITEME_VOICE_ACK_AFTER_MS", "300"))
    poll_s: float = float(os.environ.get("BITEME_VOICE_POLL_MS", "30")) / 1000
    vad_rms: float = float(os.environ.get("BITEME_VOICE_VAD_RMS", "500"))
    auto_barge_in: bool = os.environ.get("BITEME_VOICE_AUTO_BARGE_IN", "1") not in ("0", "false", "off")
    max_turn_s: float = float(os.environ.get("BITEME_VOICE_MAX_TURN_SECONDS", "60"))
    speech_wait_s: float = 30.0


@dataclass
class Turn:
    no: int
    task_id: str
    language: str
    speaker: tuple[str, str] | None
    t_speech_end: float
    t_final: float
    route: dict
    t_planned: float | None = None
    t_first_text: float | None = None
    t_first_audio: float | None = None
    t_first_reply_audio: float | None = None
    tts_first_chunk_ms: float | None = None
    ack_played: bool = False
    suppressed: bool = False
    interrupted: bool = False
    forwarded: bool = False
    queued: int = 0
    utterances: int = 0
    chunker: SentenceChunker = field(default_factory=SentenceChunker)
    spoken: asyncio.Event = field(default_factory=asyncio.Event)
    notes: list[str] = field(default_factory=list)


@dataclass
class Utterance:
    id: str
    turn: Turn
    text: str
    kind: str = "reply"                 # reply | ack | notice
    audio: bytes | None = None
    clip_id: str | None = None


class VoiceSession:
    def __init__(self, ws, rt, user_id, settings: VoiceSettings | None = None):
        self.ws, self.rt, self.user_id = ws, rt, user_id
        self.s = settings or VoiceSettings()
        svc = rt.services
        self.stt, self.tts = svc.get("stt"), svc.get("tts")
        self.translator, self.acks = svc.get("translator"), svc.get("ack_store")
        self.id = uuid.uuid4().hex[:12]
        self.language, self.auto_language = "en-IN", True
        self.voice_id: str | None = None
        self.sample_rate = 16000
        self.conversation_id: str | None = None
        self.turn: Turn | None = None
        self.turn_no = 0
        self.traces: list[dict] = []
        self._send_lock = asyncio.Lock()
        self._queue: asyncio.Queue[Utterance] = asyncio.Queue()
        self._playing: tuple[Utterance, asyncio.Task] | None = None
        self._tasks: set[asyncio.Task] = set()
        self._stt_session = None
        self._stt_reader: asyncio.Task | None = None
        self._last_voice_t: float | None = None
        self._explicit_end_t: float | None = None
        self._stt_unavailable_sent = False
        self._db_lock = threading.Lock()
        self._db = None
        self.closed = False

    # ------------------------------------------------------------------ plumbing
    def _spawn(self, coro) -> asyncio.Task:
        t = asyncio.ensure_future(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        return t

    async def send_json(self, d: dict) -> None:
        if self.closed:
            return
        async with self._send_lock:
            with contextlib.suppress(Exception):
                await self.ws.send_text(json.dumps(d, default=str, ensure_ascii=False))

    async def send_bytes(self, b: bytes) -> None:
        if self.closed:
            return
        async with self._send_lock:
            with contextlib.suppress(Exception):
                await self.ws.send_bytes(b)

    async def voice_event(self, typ: EventType, data: dict, task_id: str | None = None) -> None:
        await self.send_json({"v": 1, "task_id": task_id, "seq": None, "type": typ.value,
                              "ts": datetime.now(timezone.utc).isoformat(), "data": data})

    def _db_call(self, fn, *a):
        with self._db_lock:
            if self._db is None or self._db.closed:
                self._db = self.rt.factory(autocommit=True)
            return fn(self._db, *a)

    async def db(self, fn, *a):
        return await asyncio.to_thread(self._db_call, fn, *a)

    # ------------------------------------------------------------------ lifecycle
    async def run(self) -> None:
        speaker = self._spawn(self._speaker_loop())
        try:
            while True:
                msg = await self.ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
                if msg.get("bytes") is not None:
                    if self.conversation_id is None:
                        await self.start({})
                    await self.on_audio(msg["bytes"])
                elif msg.get("text") is not None:
                    try:
                        m = json.loads(msg["text"])
                    except ValueError:
                        await self.voice_event(EventType.voice_error, {"code": "bad_message"})
                        continue
                    if await self.on_control(m) == "stop":
                        break
        finally:
            await self.close(speaker)

    async def close(self, speaker: asyncio.Task | None = None) -> None:
        self.closed = True
        if self._stt_session is not None:
            with contextlib.suppress(Exception):
                await self._stt_session.close()
        for t in list(self._tasks):
            t.cancel()
        with contextlib.suppress(Exception):
            await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._db is not None:
            with contextlib.suppress(Exception):
                self._db.close()

    async def start(self, m: dict) -> None:
        def load(c):
            return c.execute("select preferred_language, voice_id from public.profiles where user_id = %s",
                             (self.user_id,)).fetchone() or {}
        prof = await self.db(load)
        req = (m.get("language") or "auto")
        self.auto_language = req == "auto"
        self.language = L.normalize(req) or L.normalize(prof.get("preferred_language")) or "en-IN"
        self.voice_id = m.get("voice_id") or prof.get("voice_id")
        sr = int(m.get("sample_rate") or 16000)
        self.sample_rate = sr if sr in (8000, 16000) else 16000

        def conv(c):
            row = turns.conversation(c, self.user_id, m.get("conversation_id"), self.language)
            return str(row["id"])
        self.conversation_id = await self.db(conv)
        for lang in {self.language, "en-IN"}:
            self._warm(lang)
        await self.voice_event(EventType.voice_ready, {
            "session_id": self.id, "conversation_id": self.conversation_id, "language": self.language,
            "auto_language": self.auto_language, "sample_rate": self.sample_rate, "input": "pcm_s16le",
            "audio_format": getattr(self.tts, "fmt", None), "stt": self.stt is not None, "tts": self.tts is not None,
            "speaker": (speaker_for(self.language, self.voice_id) or (None, None))[1]})

    def _warm(self, lang: str) -> None:
        spk = speaker_for(lang, self.voice_id)
        if self.acks is not None and spk:
            self.acks.warm(lang, spk[0], spk[1])

    # ------------------------------------------------------------------ input
    async def on_control(self, m: dict) -> str | None:
        typ = m.get("type")
        if typ == "start":
            await self.start(m)
        elif typ == "end_of_speech":
            self._explicit_end_t = time.perf_counter()
            if self._stt_session is not None:
                with contextlib.suppress(Exception):
                    await self._stt_session.speech_end()
        elif typ == "barge_in":
            await self.barge_in("client")
        elif typ == "text":
            if self.conversation_id is None:
                await self.start({})
            await self.on_final(str(m.get("text") or ""), m.get("language"), None, typed=True)
        elif typ == "confirm":
            await self.on_final("yes" if m.get("confirmed") else "no", "en-IN", None, typed=True)
        elif typ == "ping":
            await self.send_json({"type": "pong"})
        elif typ == "stop":
            return "stop"
        else:
            await self.voice_event(EventType.voice_error, {"code": "unknown_message", "type": typ})
        return None

    async def on_audio(self, pcm: bytes) -> None:
        if self.stt is None:
            if not self._stt_unavailable_sent:
                self._stt_unavailable_sent = True
                await self.voice_event(EventType.voice_error, {"code": "stt_unavailable",
                                                               "message": "Speech recognition is not configured; "
                                                                          "send {type:'text'} messages instead."})
            return
        if len(pcm) >= 2:
            x = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype=np.int16).astype(np.float32)
            if x.size and float(np.sqrt(np.mean(x * x))) >= self.s.vad_rms:
                self._last_voice_t = time.perf_counter()
        if self._stt_session is None:
            try:
                self._stt_session = await self.stt.open(language="auto" if self.auto_language else self.language,
                                                        sample_rate=self.sample_rate)
            except Exception as e:                          # noqa: BLE001
                await self.voice_event(EventType.voice_error, {"code": "stt_connect_failed", "message": str(e)[:200]})
                return
            self._stt_reader = self._spawn(self._read_stt(self._stt_session))
        try:
            await self._stt_session.send_audio(pcm)
        except Exception as e:                              # noqa: BLE001 — reconnect on next frame
            log.info("stt send failed, reopening: %s", e)
            self._stt_session = None

    async def _read_stt(self, sess) -> None:
        try:
            async for ev in sess.events():
                if ev.kind == "partial" and ev.text:
                    await self.voice_event(EventType.caption_partial, {"text": ev.text,
                                                                       "lang": L.normalize(ev.language)})
                    if self.s.auto_barge_in and self._playing is not None and len(ev.text) >= 3:
                        await self.barge_in("auto")
                elif ev.kind == "final":
                    if ev.text:
                        await self.on_final(ev.text, ev.language, ev.confidence)
                elif ev.kind == "error":
                    await self.voice_event(EventType.voice_error, {"code": "stt_error", "message": ev.text[:200],
                                                                   "fatal": ev.fatal})
                    if ev.fatal:
                        break
        except asyncio.CancelledError:
            raise
        except Exception as e:                              # noqa: BLE001
            log.info("stt stream ended: %s", e)
        finally:
            if self._stt_session is sess:
                self._stt_session = None

    # ------------------------------------------------------------------ turns
    async def on_final(self, text: str, stt_lang: str | None, conf: float | None, *, typed: bool = False) -> None:
        t_final = time.perf_counter()
        t_end = self._explicit_end_t or self._last_voice_t or t_final
        self._explicit_end_t = self._last_voice_t = None
        if typed and stt_lang is None and not self.auto_language:
            stt_lang = self.language
        await self.voice_event(EventType.caption_final, {"text": text, "lang": L.normalize(stt_lang) or None,
                                                         "confidence": conf, "typed": typed})
        prev = self.turn
        if prev is not None and (not prev.forwarded or self._playing is not None or not self._queue.empty()):
            await self.barge_in("new_utterance")
        rl = await asyncio.to_thread(ratelimit.check_decision, self.rt, self.user_id, "voice_turn")   # B9
        if not rl.allowed:
            await self.voice_event(EventType.voice_error, {"code": "rate_limited", "message": "Too many requests",
                                                           "retry_after_s": rl.retry_after_s})
            return
        self.turn_no += 1
        try:
            plan = await asyncio.to_thread(
                turns.plan_turn, self.rt, self.user_id, conversation_id=self.conversation_id, text=text,
                stt_language=stt_lang if not typed or stt_lang else None, stt_confidence=conf,
                session_language=self.language, voice_id=self.voice_id,
                idempotency_key=f"voice:{self.user_id}:{self.id}:{self.turn_no}")
        except Exception as e:                              # noqa: BLE001
            log.exception("voice turn planning failed")
            await self.voice_event(EventType.voice_error, {"code": "turn_failed", "message": str(e)[:200]})
            return
        task = plan.task
        self.conversation_id = (task["input"] or {}).get("conversation_id") or self.conversation_id
        if plan.language != self.language and self.auto_language and plan.language_source in ("stt", "lid", "script"):
            self.language = plan.language
            self._warm(self.language)
        turn = Turn(self.turn_no, str(task["id"]), plan.language, speaker_for(plan.language, self.voice_id),
                    t_end, t_final, plan.route, t_planned=time.perf_counter(), notes=list(plan.notes))
        self.turn = turn
        if plan.highlight:
            await self.voice_event(EventType.ui_highlight, {"target_id": plan.highlight}, turn.task_id)
        if task["status"] == "queued":
            self._kick(task)
        if plan.ack_clip_id:
            self._spawn(self._maybe_ack(turn, plan.ack_clip_id))
        self._spawn(self._forward(turn, plan.start_seq))

    def _kick(self, task: dict) -> None:
        rt = self.rt

        def go():
            try:
                with rt.factory() as c:
                    rt.runner.run_inline(c, task)
            except Exception:                               # noqa: BLE001 — the worker will retry it
                log.exception("inline voice turn failed to start; worker will retry")
        threading.Thread(target=go, daemon=True, name=f"voice-{task['id']}").start()

    async def _maybe_ack(self, turn: Turn, clip_id: str) -> None:
        await asyncio.sleep(self.s.ack_after_ms / 1000)
        if turn.suppressed or turn.utterances > 0 or (turn.forwarded and turn.queued == 0):
            return
        clip = self.acks.get(clip_id) if self.acks is not None else None
        if clip is None:
            turn.notes.append("ack_clip_missing")
            return
        turn.ack_played = True
        self._enqueue(Utterance(f"ack-{turn.no}", turn, clip.text, "ack", clip.audio, clip.clip_id))

    async def _forward(self, turn: Turn, start_seq: int) -> None:
        seq, deadline = start_seq, time.monotonic() + self.s.max_turn_s
        tid = uuid.UUID(turn.task_id)

        def fetch(c, after):
            repo = TaskRepo(c)
            status = repo.get(tid)["status"]
            return status, repo.events_since(tid, after, limit=500)
        try:
            while True:
                status, evs = await self.db(fetch, seq)
                for e in evs:
                    seq = e["seq"]
                    await self._on_event(turn, e)
                if (status in TERMINAL or status == "waiting_user") and len(evs) < 500:
                    break
                if time.monotonic() > deadline:
                    turn.notes.append("forward_timeout")
                    break
                await asyncio.sleep(self.s.poll_s)
            for s in turn.chunker.flush():
                self._speak(turn, s)
        finally:
            turn.forwarded = True
            if turn.queued == 0:
                turn.spoken.set()
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(turn.spoken.wait(), self.s.speech_wait_s)
        await self._trace(turn)

    async def _on_event(self, turn: Turn, e: dict) -> None:
        typ, data = e["type"], dict(e["data"] or {})
        if typ == EventType.text_delta.value:
            if turn.t_first_text is None:
                turn.t_first_text = time.perf_counter()
            if not turn.suppressed:
                for s in turn.chunker.feed(data.get("text") or ""):
                    self._speak(turn, s)
        elif typ == EventType.card.value and not turn.language.startswith("en") and self.translator is not None:
            data["card"] = await asyncio.to_thread(self._translate_card, data.get("card") or {}, turn.language)
        elif typ == EventType.waiting_user.value and data.get("reason") == "needs_confirmation":
            card = data.get("card") or {}
            await asyncio.to_thread(turns.remember_pending_confirm, self.rt, self.user_id, self.conversation_id,
                                    turn.task_id, card.get("action"))
            self._speak(turn, await self._localize(f"{card.get('prompt') or 'Are you sure?'} "
                                                   f"Say “yes” to confirm or “no” to cancel.", turn.language))
            if not turn.language.startswith("en") and self.translator is not None:
                data["card"] = await asyncio.to_thread(self._translate_card, card, turn.language)
        elif typ == EventType.task_failed.value and ((data.get("error") or {}).get("code") != "cancelled"):
            self._speak(turn, await self._localize("Sorry, something went wrong there. Please try again.",
                                                   turn.language))
        env = EventEnvelope(task_id=e["task_id"], seq=e["seq"], type=typ, ts=e["created_at"], data=data)
        await self.send_json(json.loads(env.model_dump_json()))

    async def _localize(self, text: str, lang: str) -> str:
        if lang.startswith("en") or self.translator is None:
            return text
        try:
            with obs.scope(tool="voice.translate"):
                return await asyncio.to_thread(self.translator.translate, text, "en-IN", lang)
        except Exception:                                   # noqa: BLE001
            return text

    def _translate_card(self, card: dict, lang: str) -> dict:
        """Translate display sentences only (headline, prompt, label, notes, reasons). Dish names, numbers and
        ids stay as they are; originals are kept in `original_text` so the UI can toggle."""
        out, orig = dict(card), {}

        def tr(s):
            try:
                return self.translator.translate(s, "en-IN", lang)
            except Exception:                               # noqa: BLE001
                return s
        for k in CARD_TEXT_KEYS:
            if isinstance(card.get(k), str) and card[k]:
                orig[k], out[k] = card[k], tr(card[k])
        if isinstance(card.get("items"), list):
            items = []
            for i, it in enumerate(card["items"]):
                it = dict(it)
                if isinstance(it.get("reasons"), list) and it["reasons"]:
                    orig[f"items.{i}.reasons"] = it["reasons"]
                    it["reasons"] = [tr(r) for r in it["reasons"]]
                items.append(it)
            out["items"] = items
        if orig:
            out["lang"], out["original_text"] = lang, orig
        return out

    # ------------------------------------------------------------------ speech output
    def _enqueue(self, u: Utterance) -> None:
        u.turn.queued += 1
        u.turn.utterances += 1
        self._queue.put_nowait(u)

    def _speak(self, turn: Turn, text: str) -> None:
        if not text or turn.suppressed:
            return
        self._enqueue(Utterance(f"u{turn.no}-{turn.utterances + 1}", turn, text))

    def _done_one(self, turn: Turn) -> None:
        turn.queued = max(0, turn.queued - 1)
        if turn.queued == 0 and turn.forwarded:
            turn.spoken.set()

    async def _speaker_loop(self) -> None:
        while True:
            u = await self._queue.get()
            if u.turn.suppressed:
                self._done_one(u.turn)
                continue
            task = asyncio.ensure_future(self._play(u))
            self._playing = (u, task)
            try:
                await task
            except asyncio.CancelledError:
                if task.cancelled():
                    pass
                else:
                    raise
            finally:
                self._playing = None
                self._done_one(u.turn)

    async def _play(self, u: Utterance) -> None:
        turn = u.turn
        fmt = getattr(self.tts, "fmt", None) or (self.acks.fmt if self.acks else None)
        await self.voice_event(EventType.tts_start, {"utterance_id": u.id, "text": u.text, "kind": u.kind,
                                                     "format": fmt, "audio_clip_id": u.clip_id,
                                                     "spoken": bool(u.audio or (self.tts and turn.speaker))},
                               turn.task_id)
        if u.audio:
            await self.send_bytes(u.audio)
            turn.t_first_audio = turn.t_first_audio or time.perf_counter()
        elif self.tts is not None and turn.speaker is not None:
            model, spk = turn.speaker
            t0 = time.perf_counter()
            tts_scope = obs.bind(task_id=turn.task_id, tool="voice.tts")     # B9: usage/log attribution
            try:
                async for chunk in self.tts.stream(u.text, language=turn.language, speaker=spk, model=model):
                    if not chunk:
                        continue
                    now = time.perf_counter()
                    if turn.t_first_audio is None:
                        turn.t_first_audio = now
                    if turn.t_first_reply_audio is None:
                        turn.t_first_reply_audio = now
                        turn.tts_first_chunk_ms = _ms(now, t0)
                    await self.send_bytes(chunk)
            except asyncio.CancelledError:
                raise
            except Exception as e:                          # noqa: BLE001 — text is already on screen
                turn.notes.append(f"tts_error:{type(e).__name__}")
                log.info("tts failed: %s", e)
            finally:
                obs.unbind(tts_scope)
        else:
            turn.notes.append("not_spoken:no_tts")
        await self.voice_event(EventType.tts_end, {"utterance_id": u.id, "interrupted": False}, turn.task_id)

    async def barge_in(self, source: str) -> None:
        turn = self.turn
        if turn is not None:
            turn.suppressed = True
            if not turn.forwarded:
                interrupt(turn.task_id)
                turn.interrupted = True
            turn.notes.append(f"barge_in:{source}")
        while not self._queue.empty():
            u = self._queue.get_nowait()
            self._done_one(u.turn)
        if self._playing is not None:
            u, task = self._playing
            task.cancel()
            await self.voice_event(EventType.tts_end, {"utterance_id": u.id, "interrupted": True}, u.turn.task_id)
        if turn is not None:
            def log_it(c):
                MemoryRepo(c).log_interaction(self.user_id, "user", "barge_in", {"source": source, "turn": turn.no},
                                              conversation_id=self.conversation_id, task_id=uuid.UUID(turn.task_id))
            with contextlib.suppress(Exception):
                await self.db(log_it)

    # ------------------------------------------------------------------ trace
    async def _trace(self, turn: Turn) -> None:
        tr: dict[str, Any] = {
            "turn": turn.no, "task_id": turn.task_id, "language": turn.language,
            "intent": turn.route.get("intent"), "route_source": turn.route.get("source"),
            "fast": bool(turn.route.get("fast")), "tool": turn.route.get("tool"),
            "speech_end_to_final_ms": _ms(turn.t_final, turn.t_speech_end),
            "final_to_planned_ms": _ms(turn.t_planned, turn.t_final),
            "final_to_first_text_ms": _ms(turn.t_first_text, turn.t_final),
            "final_to_first_audio_ms": _ms(turn.t_first_audio, turn.t_final),
            "speech_end_to_first_audio_ms": _ms(turn.t_first_audio, turn.t_speech_end),
            "speech_end_to_first_reply_audio_ms": _ms(turn.t_first_reply_audio, turn.t_speech_end),
            "tts_first_chunk_ms": turn.tts_first_chunk_ms, "ack_played": turn.ack_played,
            "utterances": turn.utterances, "interrupted": turn.interrupted, "notes": turn.notes,
        }
        self.traces.append(tr)
        await self.voice_event(EventType.voice_trace, tr, turn.task_id)

        def log_it(c):
            MemoryRepo(c).log_interaction(self.user_id, "system", "voice_trace", tr,
                                          conversation_id=self.conversation_id, task_id=uuid.UUID(turn.task_id))
        with contextlib.suppress(Exception):
            await self.db(log_it)
