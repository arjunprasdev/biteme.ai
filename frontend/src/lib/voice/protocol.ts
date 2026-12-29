/**
 * F5 Voice Lounge — pure protocol logic for WS /api/voice/stream (backend app/voice/session.py, B7).
 * No DOM / audio here, so it is unit-testable with node --test.
 *
 * Client → server: {"type":"start", language?, voice_id?, conversation_id?, sample_rate?} · binary PCM s16le mono
 * 16 kHz · {"type":"end_of_speech"} · {"type":"barge_in"} · {"type":"text", text, language?} ·
 * {"type":"confirm", confirmed} · {"type":"ping"} · {"type":"stop"}.
 * Server → client: event envelopes (stored task events + voice-only events with seq=null) and binary audio frames
 * belonging to the utterance announced by the preceding tts.start.
 */

export interface Envelope { v?: number; task_id: string | null; seq: number | null; type: string; ts?: string; data: Record<string, unknown> }
export type ClientMessage =
  | { type: "start"; language?: string; voice_id?: string; conversation_id?: string; sample_rate?: number }
  | { type: "end_of_speech" } | { type: "barge_in" } | { type: "ping" } | { type: "stop" }
  | { type: "text"; text: string; language?: string } | { type: "confirm"; confirmed: boolean };

export type CardData = Record<string, unknown> & { card: string };
export interface UndoChip { action_id: string; label: string; expires_at: number }
export interface ConfirmCard { task_id: string; prompt: string; action: string | null }
export type TurnStatus = "listening" | "thinking" | "speaking" | "done" | "failed" | "interrupted";
export interface TurnView {
  key: number;
  task_id: string | null;
  user: string;
  userLang: string | null;
  typed: boolean;
  ack: string | null;
  step: string | null;
  textByStep: Record<string, string>;
  cards: { card: CardData; provisional: boolean }[];
  status: TurnStatus;
  error: string | null;
}
export interface LoungeState {
  conn: "idle" | "connecting" | "ready" | "closed" | "error";
  closeCode: number | null;
  sessionId: string | null;
  conversationId: string | null;
  language: string;
  autoLanguage: boolean;
  stt: boolean;
  tts: boolean;
  audioFormat: string | null;
  userPartial: string;
  turns: TurnView[];
  undo: UndoChip[];
  confirm: ConfirmCard | null;
  speaking: { utteranceId: string; text: string; format: string | null; sampleRate: number | null } | null;
  highlight: { target: string; at: number } | null;
  error: { code: string; message: string } | null;
  nextKey: number;
}

export const initialLounge = (language = "en-IN"): LoungeState => ({
  conn: "idle", closeCode: null, sessionId: null, conversationId: null, language, autoLanguage: true,
  stt: true, tts: true, audioFormat: null, userPartial: "", turns: [], undo: [], confirm: null, speaking: null,
  highlight: null, error: null, nextKey: 1,
});

const isObj = (x: unknown): x is Record<string, unknown> => !!x && typeof x === "object" && !Array.isArray(x);
const str = (x: unknown): string | null => (typeof x === "string" && x ? x : null);
const MAX_TURNS = 30;
export const UNDO_UI_MS = 10_000;

/** Parses one WS text frame. Returns null for non-envelopes (e.g. {"type":"pong"}) or garbage. */
export function parseServerText(raw: string): Envelope | null {
  let m: unknown;
  try { m = JSON.parse(raw); } catch { return null; }
  if (!isObj(m) || typeof m.type !== "string" || !isObj(m.data)) return null;
  return {
    v: typeof m.v === "number" ? m.v : 1,
    task_id: typeof m.task_id === "string" ? m.task_id : null,
    seq: typeof m.seq === "number" ? m.seq : null,
    type: m.type,
    ts: typeof m.ts === "string" ? m.ts : undefined,
    data: m.data,
  };
}

function newTurn(s: LoungeState, user: string, lang: string | null, typed: boolean): [LoungeState, TurnView] {
  const t: TurnView = { key: s.nextKey, task_id: null, user, userLang: lang, typed, ack: null, step: null,
    textByStep: {}, cards: [], status: "thinking", error: null };
  return [{ ...s, nextKey: s.nextKey + 1 }, t];
}

/** Which turn an event belongs to: same task_id, else the newest turn without a task id, else the newest turn. */
function turnIndex(turns: TurnView[], taskId: string | null): number {
  if (taskId) {
    const i = turns.findIndex((t) => t.task_id === taskId);
    if (i !== -1) return i;
    for (let j = turns.length - 1; j >= 0; j--) if (!turns[j].task_id) return j;
  }
  return turns.length - 1;
}

function patchTurn(s: LoungeState, taskId: string | null, fn: (t: TurnView) => TurnView): LoungeState {
  let turns = s.turns;
  let i = turnIndex(turns, taskId);
  if (i === -1) {                                   // an event without a caption (e.g. replayed): open a turn
    const [s2, t] = newTurn(s, "", null, false);
    s = s2;
    turns = [...turns, t];
    i = turns.length - 1;
  }
  const cur = turns[i];
  const next = fn(taskId && !cur.task_id ? { ...cur, task_id: taskId } : cur);
  return { ...s, turns: turns.map((t, j) => (j === i ? next : t)) };
}

const errorText = (e: unknown): string | null => (isObj(e) ? str(e.message) ?? str(e.code) : str(e));

/** Pure reducer: one server envelope → next lounge state. Side effects (navigate, audio) live in the hook. */
export function reduceLounge(s: LoungeState, e: Envelope, now = Date.now()): LoungeState {
  const d = e.data;
  switch (e.type) {
    case "voice.ready":
      return { ...s, conn: "ready", error: null, sessionId: str(d.session_id), conversationId: str(d.conversation_id) ?? s.conversationId,
        language: str(d.language) ?? s.language, autoLanguage: d.auto_language !== false, stt: d.stt !== false,
        tts: d.tts !== false, audioFormat: str(d.audio_format) };
    case "caption.partial":
      return { ...s, userPartial: str(d.text) ?? "" };
    case "caption.final": {
      const lang = str(d.lang);
      const [s2, t] = newTurn(s, str(d.text) ?? "", lang, d.typed === true);
      return { ...s2, userPartial: "", confirm: null, language: lang ?? s2.language, turns: [...s2.turns, t].slice(-MAX_TURNS) };
    }
    case "ack":
      return patchTurn(s, e.task_id, (t) => ({ ...t, ack: str(d.text) }));
    case "step.started":
    case "tool.started": {
      const name = str(d.name) ?? str(d.tool);
      const stepNo = typeof d.step_no === "number" ? String(d.step_no) : null;
      return patchTurn(s, e.task_id, (t) => {
        const textByStep = { ...t.textByStep };
        if (e.type === "step.started" && stepNo !== null && stepNo in textByStep) delete textByStep[stepNo]; // re-run → replace
        return { ...t, step: name ?? t.step, textByStep, status: t.status === "speaking" ? t.status : "thinking" };
      });
    }
    case "text.delta": {
      const k = typeof d.step_no === "number" ? String(d.step_no) : "_";
      return patchTurn(s, e.task_id, (t) => ({ ...t, textByStep: { ...t.textByStep, [k]: (t.textByStep[k] ?? "") + (str(d.text) ?? "") } }));
    }
    case "card": {
      const c = d.card;
      if (!isObj(c) || typeof c.card !== "string") return s;
      if (c.card === "undo") return addUndo(s, c, now);
      const provisional = d.provisional === true;
      return patchTurn(s, e.task_id, (t) => ({
        ...t,
        cards: [...t.cards.filter((x) => !(x.provisional && x.card.card === c.card && !provisional)), { card: c as CardData, provisional }],
      }));
    }
    case "waiting_user": {
      const c = d.card;
      if (d.reason === "needs_confirmation" && isObj(c)) {
        const conf: ConfirmCard = { task_id: str(c.task_id) ?? e.task_id ?? "", prompt: str(c.prompt) ?? "Are you sure?", action: str(c.action) };
        return { ...patchTurn(s, e.task_id, (t) => ({ ...t, status: "done" })), confirm: conf };
      }
      return patchTurn(s, e.task_id, (t) => ({ ...t, status: "done" }));
    }
    case "task.finished":
      return patchTurn(s, e.task_id, (t) => ({ ...t, step: null, status: t.status === "speaking" ? "speaking" : t.status === "interrupted" ? t.status : "done" }));
    case "task.failed": {
      const code = isObj(d.error) ? str(d.error.code) : null;
      return patchTurn(s, e.task_id, (t) => ({ ...t, step: null, status: code === "cancelled" ? "interrupted" : "failed",
        error: code === "cancelled" ? null : errorText(d.error) }));
    }
    case "tts.start":
      return { ...patchTurn(s, e.task_id, (t) => ({ ...t, status: "speaking" })),
        speaking: { utteranceId: str(d.utterance_id) ?? `u${now}`, text: str(d.text) ?? "",
          format: str(d.format) ?? str(d.audio_format) ?? s.audioFormat,
          sampleRate: typeof d.sample_rate === "number" ? d.sample_rate : null } };
    case "tts.end": {
      const interrupted = d.interrupted === true;
      const s2 = s.speaking && (!str(d.utterance_id) || str(d.utterance_id) === s.speaking.utteranceId) ? { ...s, speaking: null } : s;
      return patchTurn(s2, e.task_id, (t) => ({ ...t, status: interrupted ? "interrupted" : t.status === "speaking" ? "done" : t.status }));
    }
    case "ui.highlight": {
      const target = str(d.target_id);
      return target ? { ...s, highlight: { target, at: now } } : s;
    }
    case "voice.error": {
      const code = str(d.code) ?? "error";
      return { ...s, error: { code, message: str(d.message) ?? code }, stt: code === "stt_unavailable" ? false : s.stt };
    }
    default:
      return s;
  }
}

function addUndo(s: LoungeState, c: Record<string, unknown>, now: number): LoungeState {
  const id = str(c.action_id);
  if (!id) return s;
  const serverExp = str(c.expires_at) ? Date.parse(c.expires_at as string) : NaN;
  const exp = Math.min(now + UNDO_UI_MS, Number.isFinite(serverExp) ? serverExp : Infinity);
  const chip: UndoChip = { action_id: id, label: str(c.label) ?? "Undo", expires_at: exp };
  return { ...s, undo: [...s.undo.filter((u) => u.action_id !== id), chip] };
}

export const liveUndo = (s: LoungeState, now = Date.now()) => s.undo.filter((u) => u.expires_at > now);
export const dropUndo = (s: LoungeState, actionId: string): LoungeState => ({ ...s, undo: s.undo.filter((u) => u.action_id !== actionId) });

/** Assistant text of a turn in step order (text.delta without step_no last). */
export function turnText(t: TurnView): string {
  const keys = Object.keys(t.textByStep).sort((a, b) => (a === "_" ? 1 : b === "_" ? -1 : Number(a) - Number(b)));
  return keys.map((k) => t.textByStep[k]).join("").trim();
}

export type MascotState = "idle" | "listening" | "thinking" | "speaking";
/** Mascot state from real signals only: audio playing → speaking; a running step → thinking; open mic → listening. */
export function mascotState(s: LoungeState, micOpen: boolean): MascotState {
  if (s.speaking) return "speaking";
  const last = s.turns[s.turns.length - 1];
  if (last && last.status === "thinking" && last.step) return "thinking";
  if (micOpen) return "listening";
  return "idle";
}

/** ui.navigate {screen, params} → app path; unknown screens → null (ignored, never guessed). */
const SCREENS: Record<string, string> = { home: "/", eat_out: "/scan", scan: "/scan", camera: "/scan", menu: "/scan",
  cook: "/cook", today: "/today", log: "/today", me: "/me", profile: "/me", settings: "/me" };
export function pathForScreen(screen: unknown, params?: unknown): string | null {
  const base = typeof screen === "string" ? SCREENS[screen.toLowerCase()] : undefined;
  if (!base) return null;
  if (base === "/today" && isObj(params) && typeof params.log === "string") return `/today?log=${encodeURIComponent(params.log)}`;
  return base;
}

/** WS URL: explicit VITE_VOICE_WS_URL, else the API base (or page origin) with ws(s) scheme. Token in the query. */
export function voiceWsUrl(opts: { explicit?: string | null; apiBase?: string | null; origin: string; token: string }): string {
  let base: string;
  if (opts.explicit) base = opts.explicit;
  else {
    const root = (opts.apiBase || opts.origin).replace(/\/+$/, "").replace(/\/api$/, "");
    base = `${root}/api/voice/stream`;
  }
  base = base.replace(/^http(s?):\/\//, (_m, s: string) => `ws${s}://`);
  return `${base}${base.includes("?") ? "&" : "?"}access_token=${encodeURIComponent(opts.token)}`;
}

export const CLOSE_REASONS: Record<number, string> = {
  4401: "Please sign in again to use voice.",
  4429: "Voice is busy — try again in a minute.",
  4503: "Voice isn't available right now.",
};

export const LANGUAGES: { code: string; label: string }[] = [
  { code: "auto", label: "Auto" }, { code: "en-IN", label: "English" }, { code: "hi-IN", label: "हिन्दी" },
  { code: "ta-IN", label: "தமிழ்" }, { code: "kn-IN", label: "ಕನ್ನಡ" }, { code: "te-IN", label: "తెలుగు" },
  { code: "ml-IN", label: "മലയാളം" }, { code: "bn-IN", label: "বাংলা" }, { code: "mr-IN", label: "मराठी" },
  { code: "gu-IN", label: "ગુજરાતી" }, { code: "pa-IN", label: "ਪੰਜਾਬੀ" }, { code: "od-IN", label: "ଓଡ଼ିଆ" },
];
export const languageLabel = (code: string | null) => LANGUAGES.find((l) => l.code === code)?.label ?? code ?? "—";
