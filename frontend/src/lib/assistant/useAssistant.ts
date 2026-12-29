import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { requestJson } from "../runtime/client";
import { newIdempotencyKey } from "../runtime/useAction";
import { useTaskStream } from "../runtime/useTaskStream";
import { dropUndo, initialLounge, pathForScreen, reduceLounge, type Envelope, type LoungeState } from "../voice/protocol";
import { navigateApp } from "../voice/useVoiceSession";
import { freshEvents, keysToRefresh, turnBody, turnError, type SeqEvent } from "./chat";

const CONV_KEY = "biteme.assistant.conversation";
const LANG_KEY = "biteme.assistant.language";
const ss = {
  get: (k: string) => { try { return window.sessionStorage.getItem(k); } catch { return null; } },
  set: (k: string, v: string | null) => { try { if (v) window.sessionStorage.setItem(k, v); else window.sessionStorage.removeItem(k); } catch { /* ignore */ } },
};

export interface Assistant {
  state: LoungeState;
  busy: boolean;
  language: string;
  setLanguage: (code: string) => void;
  send: (text: string) => void;
  confirm: (yes: boolean) => void;
  undo: (actionId: string) => void;
  reset: () => void;
}

/**
 * Text assistant over POST /api/assistant/turn (stream:false) + the task's SSE (F1 useTaskStream). One turn at a
 * time; events are deduped by seq and folded by F5's reduceLounge. ui.navigate moves the app (onNavigate closes).
 */
export function useAssistant(onNavigate?: (path: string) => void): Assistant {
  const qc = useQueryClient();
  const [state, setState] = useState<LoungeState>(() => initialLounge(ss.get(LANG_KEY) ?? "en-IN"));
  const [language, setLang] = useState<string>(() => ss.get(LANG_KEY) ?? "en-IN");
  const [task, setTask] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const conv = useRef<string | null>(ss.get(CONV_KEY));
  const seen = useRef<Record<string, number>>({});
  const turnEvents = useRef<SeqEvent[]>([]);
  const stream = useTaskStream(task);

  const apply = (e: Envelope) => setState((s) => reduceLounge(s, e));

  useEffect(() => {
    const { fresh, seen: next } = freshEvents(stream.events as unknown as SeqEvent[], seen.current);
    seen.current = next;
    for (const e of fresh) {
      turnEvents.current.push(e);
      if (e.type === "ui.navigate") {
        const path = pathForScreen(e.data.screen, e.data.params);
        if (path) { navigateApp(path); onNavigate?.(path); }
      }
      if (e.type === "task.finished" || e.type === "task.failed") {
        for (const k of keysToRefresh(turnEvents.current)) void qc.invalidateQueries({ queryKey: k });
        turnEvents.current = [];
      }
      apply(e as unknown as Envelope);
    }
  }, [stream.events.length, task]);

  const busy = sending || (!!task && (stream.state === "connecting" || stream.state === "live"));

  const send = (text: string) => {
    const body = turnBody(text, language, conv.current);
    if (!body.text || busy) return;
    apply({ task_id: null, seq: null, type: "caption.final", data: { text: body.text, typed: true, lang: body.language } });
    setSending(true);
    requestJson<{ task_id: string; conversation_id?: string }>("/assistant/turn", {
      method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": newIdempotencyKey("turn") },
      body: JSON.stringify(body),
    }).then((r) => {
      if (r.conversation_id) { conv.current = r.conversation_id; ss.set(CONV_KEY, r.conversation_id); }
      turnEvents.current = [];
      setTask(r.task_id);
    }).catch((err: unknown) => {
      apply({ task_id: null, seq: null, type: "task.failed", data: { error: { code: "send_failed", message: turnError(err) } } });
    }).finally(() => setSending(false));
  };

  const confirm = (yes: boolean) => {
    const id = state.confirm?.task_id;
    setState((s) => ({ ...s, confirm: null }));
    if (!id) return;
    const req = yes
      ? requestJson(`/tasks/${id}/resume`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ input: { confirmed: true } }) })
      : requestJson(`/tasks/${id}/cancel`, { method: "POST" });
    req.then(() => { if (id === task) stream.reconnect(); else setTask(id); })
      .catch((err: unknown) => apply({ task_id: id, seq: null, type: "task.failed", data: { error: { code: "confirm_failed", message: turnError(err) } } }));
  };

  const undo = (actionId: string) => {
    setState((s) => dropUndo(s, actionId));
    requestJson(`/actions/${actionId}/undo`, { method: "POST", headers: { "Idempotency-Key": `undo:${actionId}` } })
      .then(() => qc.invalidateQueries({ queryKey: ["v3"] }))
      .catch((err: unknown) => apply({ task_id: null, seq: null, type: "voice.error", data: { code: "undo_failed", message: turnError(err) } }));
  };

  const setLanguage = (code: string) => { setLang(code); ss.set(LANG_KEY, code); };
  const reset = () => {
    conv.current = null; ss.set(CONV_KEY, null);
    seen.current = {}; turnEvents.current = [];
    setTask(null);
    setState(initialLounge(language));
  };

  return { state, busy, language, setLanguage, send, confirm, undo, reset };
}
