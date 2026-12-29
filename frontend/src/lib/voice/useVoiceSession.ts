import { useEffect, useRef, useState } from "react";
import { requestJson } from "../runtime/client";
import { supabase } from "../supabase";
import { useTaskStream } from "../runtime/useTaskStream";
import { Vad, levelFromRms } from "./audio";
import { MicCapture } from "./mic";
import { audioContext, TtsPlayer } from "./player";
import {
  CLOSE_REASONS, dropUndo, initialLounge, parseServerText, pathForScreen, reduceLounge, voiceWsUrl,
  type ClientMessage, type Envelope, type LoungeState,
} from "./protocol";
import { currentVoice, VOICE_EVENT } from "../personal/voicePrefs";

const ENV = import.meta.env as Record<string, string | undefined>;

/** F6: the voice picked on /you (device setting) rides on every `start`; Automatic sends none. */
const voiceField = (): { voice_id?: string } => { const v = currentVoice(); return v ? { voice_id: v } : {}; };

/** Moves the app (react-router BrowserRouter listens to popstate) without needing the router context here. */
export function navigateApp(path: string) {
  if (typeof window === "undefined" || window.location.pathname + window.location.search === path) return;
  window.history.pushState({}, "", path);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

/** ui.highlight: [data-voice-target=id] (reco_item_id, …), else [data-voice-rank=n] for numeric ids. */
export function highlightTarget(target: string) {
  if (typeof document === "undefined") return;
  const esc = (s: string) => (typeof CSS !== "undefined" && CSS.escape ? CSS.escape(s) : s.replace(/"/g, '\\"'));
  const el = document.querySelector<HTMLElement>(`[data-voice-target="${esc(target)}"]`)
    ?? (/\d+$/.test(target) ? document.querySelector<HTMLElement>(`[data-voice-rank="${/(\d+)$/.exec(target)?.[1]}"]`) : null);
  if (!el) return;
  el.classList.add("vl-highlight");
  el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  window.setTimeout(() => el.classList.remove("vl-highlight"), 2500);
}

async function accessToken(): Promise<string> {
  if (!supabase) throw new Error("Sign in to use voice.");
  const { data } = await supabase.auth.getSession();
  const t = data.session?.access_token;
  if (!t) throw new Error("Sign in to use voice.");
  return t;
}

export interface VoiceSession {
  state: LoungeState;
  micOpen: boolean;
  micError: string | null;
  micLevel: () => number;
  ttsLevel: () => number;
  fallback: boolean;                 // WS unavailable → typed turns over POST /api/assistant/turn
  connect: (language?: string) => void;
  disconnect: () => void;
  startMic: () => Promise<void>;
  stopMic: () => void;
  bargeIn: () => void;
  sendText: (text: string) => void;
  confirm: (yes: boolean) => void;
  undo: (actionId: string) => Promise<void>;
  setLanguage: (code: string) => void;
  onNavigate: (fn: ((path: string) => void) | null) => void;
}

/**
 * One Voice Lounge session over WS /api/voice/stream. Captions, cards, undo/confirm and mascot signals come only
 * from server events; audio goes to a gapless player that a local barge-in silences immediately.
 */
export function useVoiceSession(): VoiceSession {
  const [state, setState] = useState<LoungeState>(() => initialLounge());
  const [micOpen, setMicOpen] = useState(false);
  const [micError, setMicError] = useState<string | null>(null);
  const [fallback, setFallback] = useState(false);
  const [httpTask, setHttpTask] = useState<string | null>(null);
  const ws = useRef<WebSocket | null>(null);
  const player = useRef<TtsPlayer | null>(null);
  const mic = useRef<MicCapture | null>(null);
  const vad = useRef(new Vad());
  const micLevel = useRef(0);
  const lang = useRef("auto");
  const conv = useRef<string | null>(null);
  const attempts = useRef(0);
  const wanted = useRef(false);
  const ping = useRef<number | null>(null);
  const navHook = useRef<((path: string) => void) | null>(null);
  const seen = useRef(0);
  const suppress = useRef(false);                          // after a local barge-in: drop racing tts.start until the server confirms
  const suppressTimer = useRef<number | null>(null);
  const micLevelFn = useRef(() => micLevel.current).current;
  const ttsLevelFn = useRef(() => player.current?.level() ?? 0).current;

  const apply = (e: Envelope) => setState((s) => {
    const n = reduceLounge(s, e);
    if (n.conversationId) conv.current = n.conversationId;
    return n;
  });

  const send = (m: ClientMessage | ArrayBuffer) => {
    const w = ws.current;
    if (!w || w.readyState !== WebSocket.OPEN) return false;
    w.send(m instanceof ArrayBuffer ? m : JSON.stringify(m));
    return true;
  };

  const ensurePlayer = () => {
    if (!player.current) {
      const ctx = audioContext();
      if (ctx) player.current = new TtsPlayer(ctx);
    }
    return player.current;
  };

  const sideEffects = (e: Envelope) => {
    const d = e.data;
    if (e.type === "caption.final") suppress.current = false;
    if (e.type === "tts.start") {
      if (suppress.current) return;
      ensurePlayer()?.begin(typeof d.utterance_id === "string" ? d.utterance_id : `u${Date.now()}`,
        typeof d.format === "string" ? d.format : typeof d.audio_format === "string" ? d.audio_format : null,
        typeof d.sample_rate === "number" ? d.sample_rate : null);
    } else if (e.type === "tts.end") {
      if (d.interrupted === true) { player.current?.stopAll(); suppress.current = false; }
      else player.current?.end(typeof d.utterance_id === "string" ? d.utterance_id : null);
    } else if (e.type === "ui.navigate") {
      const path = pathForScreen(d.screen, d.params);
      if (path) { navigateApp(path); navHook.current?.(path); }
    } else if (e.type === "ui.highlight" && typeof d.target_id === "string") {
      window.setTimeout(() => highlightTarget(d.target_id as string), 50);  // after the card renders
    }
  };

  const connect = (language?: string) => {
    if (language) lang.current = language;
    wanted.current = true;
    if (ws.current && ws.current.readyState <= WebSocket.OPEN) return;
    setState((s) => ({ ...s, conn: "connecting", error: null }));
    accessToken().then((token) => {
      const url = voiceWsUrl({ explicit: ENV.VITE_VOICE_WS_URL ?? null, apiBase: ENV.VITE_API_BASE_URL ?? ENV.VITE_API_URL ?? null,
        origin: window.location.origin, token });
      const w = new WebSocket(url);
      w.binaryType = "arraybuffer";
      ws.current = w;
      w.onopen = () => {
        attempts.current = 0;
        setFallback(false);
        w.send(JSON.stringify({ type: "start", language: lang.current, sample_rate: 16000, ...voiceField(),
          ...(conv.current ? { conversation_id: conv.current } : {}) }));
        ping.current = window.setInterval(() => send({ type: "ping" }), 25_000);
      };
      w.onmessage = (ev: MessageEvent) => {
        if (typeof ev.data === "string") {
          const e = parseServerText(ev.data);
          if (!e || (e.type === "tts.start" && suppress.current)) return;   // racing sentence after our barge-in
          sideEffects(e);
          apply(e);
        } else if (ev.data instanceof ArrayBuffer) {
          player.current?.push(ev.data);
        }
      };
      w.onclose = (ev: CloseEvent) => {
        if (ping.current) window.clearInterval(ping.current);
        ws.current = null;
        player.current?.stopAll();
        const fatal = ev.code === 4401 || ev.code === 4429 || ev.code === 4503;
        setState((s) => ({ ...s, conn: fatal ? "error" : "closed", closeCode: ev.code, speaking: null,
          error: CLOSE_REASONS[ev.code] ? { code: String(ev.code), message: CLOSE_REASONS[ev.code] } : s.error }));
        if (fatal || !wanted.current) { if (fatal) setFallback(true); return; }
        attempts.current += 1;
        if (attempts.current > 3) { setFallback(true); return; }
        window.setTimeout(() => { if (wanted.current) connect(); }, 500 * 2 ** attempts.current);
      };
    }).catch((err: unknown) => {
      setState((s) => ({ ...s, conn: "error", error: { code: "auth", message: err instanceof Error ? err.message : "Sign in to use voice." } }));
      setFallback(true);
    });
  };

  const stopMic = () => {
    mic.current?.stop();
    vad.current.reset();
    micLevel.current = 0;
    setMicOpen(false);
  };

  const bargeIn = () => {
    player.current?.stopAll();                             // silence first, then tell the server
    suppress.current = true;
    if (suppressTimer.current) window.clearTimeout(suppressTimer.current);
    suppressTimer.current = window.setTimeout(() => { suppress.current = false; }, 1500);
    setState((s) => ({ ...s, speaking: null }));
    send({ type: "barge_in" });
  };

  const startMic = async () => {
    setMicError(null);
    const ctx = audioContext();                            // created in the tap → allowed on iOS
    if (!ctx) { setMicError("Audio isn't supported in this browser — type instead."); return; }
    ensurePlayer();
    if (!ws.current) connect();
    if (!mic.current) {
      mic.current = new MicCapture((pcm, rms, frameMs) => {
        micLevel.current = levelFromRms(rms);
        const ev = vad.current.push(rms, frameMs, !!player.current?.playing);
        if (ev === "speech_start" && player.current?.playing) bargeIn();
        if (ev === "speech_end") send({ type: "end_of_speech" });
        send(pcm.buffer.slice(pcm.byteOffset, pcm.byteOffset + pcm.byteLength) as ArrayBuffer);
      });
    }
    try {
      await mic.current.start(ctx);
      setMicOpen(true);
    } catch (err) {
      const name = err instanceof DOMException ? err.name : "";
      setMicError(name === "NotAllowedError" ? "Microphone permission is off — type instead, or allow the mic."
        : err instanceof Error ? err.message : "Couldn't open the microphone — type instead.");
      stopMic();
    }
  };

  const disconnect = () => {
    wanted.current = false;
    stopMic();
    player.current?.stopAll();
    send({ type: "stop" });
    ws.current?.close(1000);
    ws.current = null;
  };

  // Typed fallback when the WS is down: POST /api/assistant/turn (CONTRACTS §8.3, stream:false) + task SSE.
  const http = useTaskStream(httpTask);
  useEffect(() => {
    for (let i = seen.current; i < http.events.length; i++) apply(http.events[i] as unknown as Envelope);
    seen.current = http.events.length;
  }, [http.events.length]);

  const sendText = (text: string) => {
    const t = text.trim().slice(0, 1000);
    if (!t) return;
    ensurePlayer();
    if (player.current?.playing) bargeIn();                // a new typed turn interrupts the reply
    if (send({ type: "text", text: t, ...(lang.current !== "auto" ? { language: lang.current } : {}) })) return;
    apply({ task_id: null, seq: null, type: "caption.final", data: { text: t, typed: true } });
    requestJson<{ task_id: string; conversation_id?: string }>("/assistant/turn", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: t, stream: false, ...(lang.current !== "auto" ? { language: lang.current } : {}) }),
    }).then((r) => { seen.current = 0; setHttpTask(r.task_id); })
      .catch((err: unknown) => apply({ task_id: null, seq: null, type: "voice.error",
        data: { code: "turn_failed", message: err instanceof Error ? err.message : "Couldn't send that." } }));
  };

  const confirm = (yes: boolean) => {
    setState((s) => ({ ...s, confirm: null }));
    if (!send({ type: "confirm", confirmed: yes })) {
      const task = state.confirm?.task_id;
      if (task && yes) void requestJson(`/tasks/${task}/resume`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ input: { confirmed: true } }) }).catch(() => undefined);
      if (task && !yes) void requestJson(`/tasks/${task}/cancel`, { method: "POST" }).catch(() => undefined);
    }
  };

  const undo = async (actionId: string) => {
    setState((s) => dropUndo(s, actionId));
    try {
      await requestJson(`/actions/${actionId}/undo`, { method: "POST", headers: { "Idempotency-Key": `undo:${actionId}` } });
    } catch (err) {
      apply({ task_id: null, seq: null, type: "voice.error", data: { code: "undo_failed", message: err instanceof Error ? err.message : "Couldn't undo." } });
    }
  };

  const setLanguage = (code: string) => {
    lang.current = code;
    send({ type: "start", language: code, sample_rate: 16000, ...voiceField(), ...(conv.current ? { conversation_id: conv.current } : {}) });
  };

  // F6: picking a voice while the lounge is open re-sends `start` (same conversation) so the next reply uses it.
  useEffect(() => {
    const onVoice = () => { send({ type: "start", language: lang.current, sample_rate: 16000, ...voiceField(),
      ...(conv.current ? { conversation_id: conv.current } : {}) }); };
    window.addEventListener(VOICE_EVENT, onVoice);
    return () => window.removeEventListener(VOICE_EVENT, onVoice);
  }, []);

  useEffect(() => () => {
    wanted.current = false;
    mic.current?.stop();
    player.current?.stopAll();
    ws.current?.close(1000);
  }, []);

  return {
    state, micOpen, micError, fallback,
    micLevel: micLevelFn,
    ttsLevel: ttsLevelFn,
    connect, disconnect, startMic, stopMic, bargeIn, sendText, confirm, undo, setLanguage,
    onNavigate: (fn) => { navHook.current = fn; },
  };
}
