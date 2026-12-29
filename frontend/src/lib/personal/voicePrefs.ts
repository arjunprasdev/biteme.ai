/**
 * F6 — voice picker. Only voice IDs the backend documents are offered (app/voice/voices.py, B7):
 *   simran_en_customer (DEFAULT, verified live in B0), aparna_hi_customer (verified live in B0),
 *   sreejith_ml_customer, ipsita_or_customer (from Sarvam's changelog, not live-tested).
 * The Content Studio signature voice is listed only when VITE_SIGNATURE_VOICE_ID is set — no ID is guessed.
 * "Automatic" sends no voice_id: the server picks a native voice per reply language.
 * The choice is stored on this device and sent as `voice_id` in the Voice Lounge `start` message
 * (the server prefers it over profiles.voice_id). No backend route writes profiles.voice_id yet.
 */

export interface VoiceOption { id: string | null; label: string; detail: string; status: "live" | "docs" | "config" | "auto" }

export const VOICE_KEY = "biteme.voice_id";
export const VOICE_EVENT = "biteme:voice-changed";
const ID_RX = /^[a-z][a-z0-9]*_[a-z]{2}_[a-z0-9]+$/;

export const isVoiceId = (x: unknown): x is string => typeof x === "string" && x.length <= 64 && ID_RX.test(x);

export function voiceCatalog(env: Record<string, string | undefined> = {}): VoiceOption[] {
  const out: VoiceOption[] = [];
  const sig = env.VITE_SIGNATURE_VOICE_ID;
  if (isVoiceId(sig)) out.push({ id: sig, label: env.VITE_SIGNATURE_VOICE_LABEL?.trim() || "BiteMe.ai signature voice",
    detail: "Our own voice (Content Studio)", status: "config" });
  out.push(
    { id: null, label: "Automatic", detail: "Matches the language you speak", status: "auto" },
    { id: "simran_en_customer", label: "Simran", detail: "English · default voice", status: "live" },
    { id: "aparna_hi_customer", label: "Aparna", detail: "Hindi", status: "live" },
    { id: "sreejith_ml_customer", label: "Sreejith", detail: "Malayalam · not yet tested by us", status: "docs" },
    { id: "ipsita_or_customer", label: "Ipsita", detail: "Odia · not yet tested by us", status: "docs" },
  );
  return out;
}

interface KV { getItem(k: string): string | null; setItem(k: string, v: string): void; removeItem(k: string): void }

export function readVoice(store: KV | null | undefined): string | null {
  try {
    const v = store?.getItem(VOICE_KEY) ?? null;
    return isVoiceId(v) ? v : null;
  } catch { return null; }
}

/** Stores (or clears, for Automatic) the voice. Returns the stored value. Invalid IDs are refused. */
export function writeVoice(store: KV | null | undefined, id: string | null): string | null {
  if (id !== null && !isVoiceId(id)) return readVoice(store);
  try {
    if (id === null) store?.removeItem(VOICE_KEY); else store?.setItem(VOICE_KEY, id);
  } catch { /* private mode: not persisted */ }
  return id;
}

/** Browser helpers (no-ops outside the browser). */
export function currentVoice(): string | null {
  return typeof window === "undefined" ? null : readVoice(window.localStorage);
}
export function chooseVoice(id: string | null): string | null {
  if (typeof window === "undefined") return null;
  const v = writeVoice(window.localStorage, id);
  window.dispatchEvent(new CustomEvent(VOICE_EVENT, { detail: { voice_id: v } }));
  return v;
}
