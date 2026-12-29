/**
 * F6 text assistant — pure helpers (no imports, node --test). The turn itself is rendered with F5's
 * reduceLounge (same CONTRACTS §4.1 envelopes as voice), so text and voice show cards/undo/confirm identically.
 */

export interface SeqEvent { task_id: string | null; seq: number | null; type: string; data: Record<string, unknown> }

/**
 * Events not applied yet. Dedupe by (task_id, seq), so an SSE reconnect / replay from seq 1 never doubles
 * text.delta. Events without a seq are always fresh. Returns the new high-water marks (input is not mutated).
 */
export function freshEvents<E extends SeqEvent>(events: readonly E[], seen: Readonly<Record<string, number>>): { fresh: E[]; seen: Record<string, number> } {
  const next: Record<string, number> = { ...seen };
  const fresh: E[] = [];
  for (const e of events) {
    if (typeof e.seq !== "number" || !e.task_id) { fresh.push(e); continue; }
    if (e.seq <= (next[e.task_id] ?? 0)) continue;
    next[e.task_id] = e.seq;
    fresh.push(e);
  }
  return { fresh, seen: next };
}

export const TURN_MAX = 1000;
export function cleanTurnText(t: string): string {
  return t.replace(/\s+/g, " ").trim().slice(0, TURN_MAX);
}

/** Body for POST /api/assistant/turn (stream=false → JSON {task_id, conversation_id, events_url, route}). */
export function turnBody(text: string, language: string, conversationId: string | null): Record<string, unknown> {
  return { text: cleanTurnText(text), stream: false, language: language && language !== "auto" ? language : "en-IN",
    ...(conversationId ? { conversation_id: conversationId } : {}) };
}

/** Readable failure for a turn request (429 carries Retry-After from F1's RuntimeError). */
export function turnError(err: unknown): string {
  const e = err as { status?: number; retryAfterSeconds?: number | null; message?: string } | null;
  if (e && e.status === 429) return `Too many messages — try again in ${Math.max(1, Math.round(e.retryAfterSeconds ?? 30))} s.`;
  if (e && e.status === 401) return "Please sign in again.";
  return (e && typeof e.message === "string" && e.message) || "Couldn't send that — check your connection and try again.";
}

/** Writes an assistant turn may have made → which client caches to refresh when it finishes. */
const WRITES: Record<string, string[][]> = {
  remember_preference: [["v3", "memory"], ["v3", "home-picks"]],
  forget_preference: [["v3", "memory"], ["v3", "home-picks"]],
  set_location: [["v3", "me"], ["v3", "home-picks"]],
  confirm_log: [["v3", "day"], ["v3", "home-picks"]],
  delete_meal: [["v3", "day"], ["v3", "home-picks"]],
  update_goal: [["v3", "day"], ["v3", "home-picks"]],
  undo: [["v3"]],
  delete_history: [["v3"]],
};
export function keysToRefresh(events: readonly SeqEvent[]): string[][] {
  const out: string[][] = [];
  const seen = new Set<string>();
  for (const e of events) {
    if (e.type !== "tool.finished") continue;
    const name = typeof e.data.name === "string" ? e.data.name : typeof e.data.tool === "string" ? e.data.tool : "";
    for (const k of WRITES[name] ?? []) { const j = k.join("/"); if (!seen.has(j)) { seen.add(j); out.push(k); } }
  }
  return out;
}
