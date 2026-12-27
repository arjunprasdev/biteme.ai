import { env } from "./env";
import { supabase } from "./supabase";
import type { Envelope, Goal, Me, Profile, ScanStatus, Targets } from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string, public retryable = false) { super(message); }
}

async function token(): Promise<string | undefined> {
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token;
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const t = await token();
  const headers = new Headers(init.headers);
  if (t) headers.set("Authorization", `Bearer ${t}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(`${env.apiUrl}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "Can't reach BiteMe right now. Check your connection.", true);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(res.status, body.error || body.detail || `Request failed (${res.status})`, !!body.retryable);
  }
  return res.json() as Promise<T>;
}

export const api = {
  me: () => req<Me>("/me"),
  updateProfile: (p: Partial<Profile> & { onboarded?: boolean }) => req<Profile>("/me/profile", { method: "PUT", body: JSON.stringify(p) }),
  previewTargets: (goal_type: string) => req<Targets & { bmr: number; maintenance: number }>(`/me/targets/preview?goal_type=${goal_type}`),
  setGoal: (type: string, targets?: Targets) => req<Goal>("/me/goal", { method: "POST", body: JSON.stringify({ type, targets }) }),
  consent: (kind: string, granted: boolean) => req("/me/consents", { method: "POST", body: JSON.stringify({ kind, granted }) }),
  createScan: (b: { channel: "ui" | "voice"; image_count: number; language_hint?: string; restaurant_name?: string; voice_session_id?: string }) =>
    req<{ scan_id: string; bucket: string; upload_paths: string[] }>("/menu-scans", { method: "POST", body: JSON.stringify(b) }),
  startScan: (id: string, images: { path: string; sha256: string }[]) =>
    req(`/menu-scans/${id}/start`, { method: "POST", body: JSON.stringify({ images }) }),
  scanStatus: (id: string) => req<ScanStatus>(`/menu-scans/${id}`),
  recommendation: (sid: string, opts: { voice?: boolean; speak?: boolean; voice_session_id?: string } = {}) => {
    const q = new URLSearchParams();
    if (opts.voice) q.set("voice", "true");
    if (opts.speak) q.set("speak", "true");
    if (opts.voice_session_id) q.set("voice_session_id", opts.voice_session_id);
    return req<Envelope>(`/recommendations/${sid}${q.size ? `?${q}` : ""}`);
  },
  voiceTurn: (audio: Blob, voice_session_id?: string) => {
    const fd = new FormData();
    const ext = audio.type.includes("mp4") ? "m4a" : audio.type.includes("ogg") ? "ogg" : "webm";
    fd.append("audio", audio, `turn.${ext}`);
    if (voice_session_id) fd.append("voice_session_id", voice_session_id);
    return req<Envelope>("/voice/turn", { method: "POST", body: fd });
  },
  pushSubscribe: (sub: PushSubscriptionJSON) => req("/push/subscribe", { method: "POST", body: JSON.stringify(sub) }),
  pushTest: () => req<{ sent: number }>("/push/test", { method: "POST" }),
};
