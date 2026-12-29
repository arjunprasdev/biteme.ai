import type { RecoItemCard, RecoListCard } from "./contracts";

const isObj = (x: unknown): x is Record<string, unknown> => !!x && typeof x === "object" && !Array.isArray(x);
const isItem = (x: unknown): x is RecoItemCard =>
  isObj(x) && typeof x.title === "string" && Array.isArray(x.components) && isObj(x.nutrition);

/**
 * Accepts the shapes the backend uses for combos — a RecoListCard, `{card: RecoListCard}`, `{items: [...]}`
 * or a bare array of RecoItemCard — and returns a RecoListCard. Server order is kept as-is
 * (anchor first, else Best → Better → Good); malformed items are dropped, never repaired.
 */
export function normalizeRecoList(x: unknown, kind: "home" | "restaurant" = "home"): RecoListCard | null {
  if (isObj(x) && isObj(x.card)) return normalizeRecoList(x.card, kind);
  const raw = Array.isArray(x) ? x : isObj(x) && Array.isArray(x.items) ? x.items : null;
  if (!raw) return null;
  const o = isObj(x) ? x : {};
  return {
    card: "reco_list",
    session_id: typeof o.session_id === "string" ? o.session_id : null,
    kind: o.kind === "restaurant" || o.kind === "home" ? o.kind : kind,
    slot: (typeof o.slot === "string" ? o.slot : null) as RecoListCard["slot"],
    headline: typeof o.headline === "string" ? o.headline : "",
    items: raw.filter(isItem),
    excluded: Array.isArray(o.excluded) ? (o.excluded.filter(isObj) as Record<string, unknown>[]) : [],
    disclaimers: Array.isArray(o.disclaimers) ? o.disclaimers.filter((d): d is string => typeof d === "string") : [],
  };
}

/** Context chip parts from the server's `context` snapshot. Only fields that are present are shown. */
export function contextParts(ctx: unknown): string[] {
  if (!isObj(ctx)) return [];
  const out: string[] = [];
  if (typeof ctx.slot === "string") out.push(ctx.slot.charAt(0).toUpperCase() + ctx.slot.slice(1));
  const place = typeof ctx.place === "string" ? ctx.place : typeof ctx.region_key === "string" ? ctx.region_key : null;
  if (place) out.push(place);
  if (typeof ctx.remaining_kcal === "number" && Number.isFinite(ctx.remaining_kcal)) {
    out.push(`${Math.max(0, Math.round(ctx.remaining_kcal))} kcal left today`);
  }
  if (typeof ctx.diet_pref === "string") out.push(ctx.diet_pref);
  return out;
}

const STEP_COPY: Record<string, string> = {
  open: "Reading your day",
  context: "Reading your day and place",
  candidates: "Finding dishes you can have",
  compose: "Building meal combos",
  rank: "Ranking for your goal",
  verify: "Checking diet and allergens",
  resolve: "Looking up nutrition sources",
  precompute: "Preparing picks",
  read: "Reading the menu",
  review: "Waiting for your review",
};

/** Copy for a real `step.*` event name; unknown steps show their own name. Never invents a step. */
export function stepCopy(name: string): string {
  const key = name.replace(/_\d+$/, "").replace(/_page$/, "");
  return STEP_COPY[key] ?? key.replace(/_/g, " ");
}

/** Latest started step name from task events, or null when no step event has arrived. */
export function currentStep(events: readonly { type: string; data: Record<string, unknown> }[]): string | null {
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i];
    if (e.type === "step.started" || e.type === "step.finished") {
      const n = e.data.name ?? e.data.step;
      if (typeof n === "string") return e.type === "step.started" ? n : null;
    }
  }
  return null;
}
