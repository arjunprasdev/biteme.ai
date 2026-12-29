/**
 * F7 — screen-reader announcements for streamed replies.
 * Streaming text must not sit in an aria-live region (each delta would be re-read). Instead the chat logs are
 * aria-live="off" and one polite region announces a reply once, when its turn finishes.
 */
export interface TurnLike { key: number | string; status: string; text: string; error: string | null; cards: number; typed?: boolean }
export interface AnnounceState { seen: Set<string>; spoken: Set<string> }

const MAX = 400;
const clip = (s: string) => (s.length > MAX ? s.slice(0, MAX - 1).trimEnd() + "…" : s);

/** Turns already finished when a surface mounts are history: never announced. */
export function primeAnnouncer(turns: TurnLike[]): AnnounceState {
  const seen = new Set<string>();
  for (const t of turns) if (t.status !== "thinking" && t.status !== "listening" && t.status !== "speaking") seen.add(String(t.key));
  return { seen, spoken: new Set() };
}

/**
 * Messages for turns that have just finished. `skipSpoken`: in the Voice Lounge a reply that was played aloud is
 * not announced again (the user already heard it); typed turns and text-only fallbacks are. Failed turns are skipped
 * because their error is rendered with role="alert". Interrupted turns are skipped.
 */
export function nextAnnouncements(prev: AnnounceState, turns: TurnLike[], skipSpoken: boolean): { state: AnnounceState; messages: string[] } {
  const seen = new Set(prev.seen), spoken = new Set(prev.spoken), messages: string[] = [];
  for (const t of turns) {
    const k = String(t.key);
    if (t.status === "speaking") spoken.add(k);
    if (seen.has(k) || (t.status !== "done" && t.status !== "failed" && t.status !== "interrupted")) continue;
    seen.add(k);
    if (t.status !== "done") continue;
    if (skipSpoken && spoken.has(k) && !t.typed) continue;
    const text = t.text.trim();
    if (text) messages.push(clip(`BiteMe.ai: ${text}`));
    else if (t.cards > 0) messages.push(`BiteMe.ai replied with ${t.cards} card${t.cards === 1 ? "" : "s"}.`);
  }
  return { state: { seen, spoken }, messages };
}

let region: HTMLElement | null = null;
function liveRegion(): HTMLElement | null {
  if (typeof document === "undefined") return null;
  if (region && region.isConnected) return region;
  region = document.getElementById("biteme-announcer");
  if (!region) {
    region = document.createElement("div");
    region.id = "biteme-announcer";
    region.className = "f7-sr";
    region.setAttribute("role", "status");
    region.setAttribute("aria-live", "polite");
    region.setAttribute("aria-atomic", "true");
    document.body.appendChild(region);
  }
  return region;
}

/** Polite announcement. The region is cleared first so the same sentence twice is still read. */
export function announce(text: string): void {
  const r = liveRegion();
  const msg = text.trim();
  if (!r || !msg) return;
  r.textContent = "";
  window.setTimeout(() => { r.textContent = msg; }, 50);
}
