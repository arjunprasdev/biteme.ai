import { requestJson } from "../runtime/client";
import { newIdempotencyKey } from "../runtime/useAction";
import { normalizeFacts, type MemoryFact } from "./memoryView";
import { locationBody, type Consent } from "./locationView";

/** F6 wire calls, through F1's requestJson (paths are relative to /api, like the F3–F5 screens). */
const JSON_HEADERS = { "Content-Type": "application/json" };

export const MEMORY_KEY = ["v3", "memory"] as const;
export const HOME_PICKS_KEY = ["v3", "home-picks"] as const;
export const ME_KEY = ["v3", "me"] as const;

export async function listMemory(): Promise<MemoryFact[]> {
  return normalizeFacts(await requestJson<unknown>("/memory?include=all"));
}

/** Correct a STATED fact (server re-parses; exactly one fact per edit, else 422). */
export async function editFact(id: string, text: string): Promise<MemoryFact | null> {
  const r = await requestJson<unknown>(`/memory/${encodeURIComponent(id)}`, {
    method: "PUT", headers: JSON_HEADERS, body: JSON.stringify({ text: text.trim() }) });
  return normalizeFacts(r)[0] ?? null;
}

/** Accept (active) or reject an INFERRED pattern. 409 = another active fact has the same key. */
export async function setPatternStatus(id: string, status: "active" | "rejected"): Promise<MemoryFact | null> {
  const r = await requestJson<unknown>(`/memory/${encodeURIComponent(id)}`, {
    method: "PUT", headers: JSON_HEADERS, body: JSON.stringify({ status }) });
  return normalizeFacts(r)[0] ?? null;
}

/** = action forget_preference (undoable). Returns the raw action response (carries the undo card). */
export function forgetFact(id: string): Promise<unknown> {
  return requestJson<unknown>(`/memory/${encodeURIComponent(id)}`, {
    method: "DELETE", headers: { "Idempotency-Key": newIdempotencyKey("forget") } });
}

/** Action remember_preference {fact} (undoable). Returns the raw action response ({result: {facts}, undo}). */
export function rememberFact(fact: string): Promise<unknown> {
  return requestJson<unknown>("/actions/remember_preference", {
    method: "POST", headers: { ...JSON_HEADERS, "Idempotency-Key": newIdempotencyKey("remember") },
    body: JSON.stringify({ fact: fact.trim() }) });
}

export function undoAction(actionId: string): Promise<unknown> {
  return requestJson<unknown>(`/actions/${encodeURIComponent(actionId)}/undo`, {
    method: "POST", headers: { "Idempotency-Key": `undo:${actionId}` } });
}

/** PUT /api/me/location. consent/city run the undoable set_location action; {} or {lat,lon} only refresh. */
export function putLocation(o: { consent?: Consent; city?: string | null; lat?: number; lon?: number }): Promise<unknown> {
  const body = locationBody(o);
  const write = "consent" in body || "city" in body;
  return requestJson<unknown>("/me/location", {
    method: "PUT", headers: { ...JSON_HEADERS, ...(write ? { "Idempotency-Key": newIdempotencyKey("loc") } : {}) },
    body: JSON.stringify(body) });
}

/** v1 GET /api/me → {profile, goal, …}. Read only for profile.location_consent / home_city when present. */
export function getMe(): Promise<unknown> {
  return requestJson<unknown>("/me");
}

/** Browser GPS (the caller's body helper rounds it). Rejects with a readable message. */
export function currentPosition(timeoutMs = 10_000): Promise<{ lat: number; lon: number }> {
  return new Promise((resolve, reject) => {
    if (typeof navigator === "undefined" || !navigator.geolocation) { reject(new Error("This browser can't share location.")); return; }
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ lat: p.coords.latitude, lon: p.coords.longitude }),
      (e) => reject(new Error(e.code === 1 ? "Location permission is off. Allow it in the browser, or pick another option."
        : e.code === 3 ? "Getting your location took too long. Try again." : "Couldn't get your location.")),
      { enableHighAccuracy: false, maximumAge: 10 * 60_000, timeout: timeoutMs });
  });
}

/** True only when the browser already granted geolocation (never triggers a prompt). */
export async function gpsAlreadyGranted(): Promise<boolean> {
  try {
    const perms = (navigator as Navigator & { permissions?: { query(d: { name: string }): Promise<{ state: string }> } }).permissions;
    if (!perms) return false;
    return (await perms.query({ name: "geolocation" })).state === "granted";
  } catch { return false; }
}
