/**
 * F4 pure view logic for the menu scan review (no runtime imports, so it is unit-testable with node --test).
 * Wire shapes follow CONTRACTS §4.2 (menu_items_review), §7.2 (task events) and §9.2/§9.3 (B5 menu_review).
 */

export interface MenuEvent { type: string; seq?: number; data: Record<string, unknown> }

/** One reviewed item. Only `page_no` and `name` are relied on; every other key is round-tripped unchanged. */
export interface MenuItemReview {
  page_no: number;
  name: string;
  menu_item_id?: string | null;
  low_confidence_fields?: string[];
  confidence?: Record<string, number>;
  [key: string]: unknown;
}

export type PageStatus = "done" | "failed" | "pending" | "not_menu";
export interface MenuItemsReviewCard {
  card: "menu_items_review";
  scan_id: string;
  pages: { page_no: number; status: PageStatus | string; error?: string | null }[];
  items: MenuItemReview[];
  provisional?: boolean;
  [key: string]: unknown;
}

export type TileState = "uploading" | "waiting" | "reading" | "done" | "failed" | "not_menu";
export interface PageTile { page_no: number; state: TileState; error: string | null }

const isObj = (x: unknown): x is Record<string, unknown> => !!x && typeof x === "object" && !Array.isArray(x);

/** Page number from a real step name (`extract_page_3`, `read_page_3`); null for anything else. */
export function pageOfStep(name: unknown): number | null {
  const m = typeof name === "string" ? /_page_(\d+)$/.exec(name) : null;
  return m ? Number(m[1]) : null;
}

export function asReviewCard(x: unknown): MenuItemsReviewCard | null {
  if (!isObj(x) || x.card !== "menu_items_review" || !Array.isArray(x.items) || !Array.isArray(x.pages)) return null;
  const items = (x.items as unknown[]).filter(
    (i): i is MenuItemReview => isObj(i) && typeof i.page_no === "number" && typeof i.name === "string");
  return { ...(x as MenuItemsReviewCard), items };
}

/** Latest menu_items_review card from `card` or `waiting_user` events (a draft save appends a newer one). */
export function latestReviewCard(events: readonly MenuEvent[]): MenuItemsReviewCard | null {
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i];
    if (e.type !== "card" && e.type !== "waiting_user") continue;
    const c = asReviewCard(e.data.card);
    if (c) return c;
  }
  return null;
}

export type ReviewPhase = "reading" | "waiting" | "resumed" | "finished" | "failed";

/**
 * Where the task is, from events only. `waiting` = the latest lifecycle event is waiting_user (edits allowed);
 * `resumed` = something ran after the last waiting_user (verify_menu draft:false was accepted).
 */
export function reviewPhase(events: readonly MenuEvent[]): ReviewPhase {
  for (let i = events.length - 1; i >= 0; i--) {
    const t = events[i].type;
    if (t === "task.finished") return "finished";
    if (t === "task.failed") return "failed";
    if (t === "waiting_user") return "waiting";
    if (t === "step.started" || t === "step.finished") {
      const sawWaiting = events.slice(0, i).some((e) => e.type === "waiting_user");
      return sawWaiting ? "resumed" : "reading";
    }
  }
  return "reading";
}

const errText = (err: unknown): string | null =>
  typeof err === "string" ? err : isObj(err) && typeof err.message === "string" ? err.message : null;

/**
 * Page tiles from real signals only: step events named `…_page_<n>` first, then the latest review card's
 * `pages` (authoritative), then local overrides (upload progress, page retries). No signal → "waiting".
 */
export function pageTiles(pageCount: number, events: readonly MenuEvent[], card: MenuItemsReviewCard | null,
  local: Readonly<Record<number, { state: TileState; error?: string | null }>> = {}): PageTile[] {
  const tiles: PageTile[] = Array.from({ length: Math.max(0, pageCount) }, (_, i) => ({ page_no: i + 1, state: "waiting", error: null }));
  const at = (n: number | null) => (n !== null && n >= 1 && n <= tiles.length ? tiles[n - 1] : null);
  for (const e of events) {
    const t = at(pageOfStep(e.data.name ?? e.data.step));
    if (!t) continue;
    if (e.type === "step.started") { t.state = "reading"; t.error = null; }
    else if (e.type === "step.finished") { t.state = "done"; t.error = null; }
    else if (e.type === "step.failed") { t.state = "failed"; t.error = errText(e.data.error); }
  }
  for (const p of card?.pages ?? []) {
    const t = at(typeof p.page_no === "number" ? p.page_no : null);
    if (!t) continue;
    if (p.status === "done" || p.status === "failed" || p.status === "not_menu") t.state = p.status;
    t.error = typeof p.error === "string" ? p.error : t.state === "failed" ? t.error : null;
  }
  for (const [n, o] of Object.entries(local)) {
    const t = at(Number(n));
    if (t) { t.state = o.state; t.error = o.error ?? null; }
  }
  return tiles;
}

/** Replaces one page's items with a retry's items (renumbered to that page, new rows). Other pages untouched. */
export function mergePageItems(items: readonly MenuItemReview[], page_no: number, retryItems: readonly MenuItemReview[]): MenuItemReview[] {
  const kept = items.filter((i) => i.page_no !== page_no);
  const added = retryItems.map((i) => ({ ...i, page_no, menu_item_id: null }));
  const out = [...kept];
  const at = out.findIndex((i) => i.page_no > page_no);
  out.splice(at === -1 ? out.length : at, 0, ...added);
  return out;
}

/** Server items with retried pages swapped in (page order kept). */
export function applyRetries(items: readonly MenuItemReview[], retries: Readonly<Record<number, readonly MenuItemReview[]>>): MenuItemReview[] {
  let out = [...items];
  for (const [p, r] of Object.entries(retries)) out = mergePageItems(out, Number(p), r);
  return out;
}

/** Fields offered for one-tap edit: known editable keys present on the item, plus any flagged field. */
export const KNOWN_FIELDS = ["name", "section", "price", "declared_kcal", "veg_flag", "description"] as const;
export const NUMERIC_FIELDS = new Set(["price", "declared_kcal"]);
export const VEG_FLAGS = ["veg", "nonveg", "egg", "unknown"] as const;

export function editableFields(item: MenuItemReview): string[] {
  const flagged = item.low_confidence_fields ?? [];
  const base = KNOWN_FIELDS.filter((f) => f === "name" || f in item || flagged.includes(f));
  const extra = flagged.filter((f) => !(KNOWN_FIELDS as readonly string[]).includes(f)
    && (item[f] === undefined || item[f] === null || typeof item[f] === "string" || typeof item[f] === "number"));
  return [...base, ...extra];
}

export const isLowConfidence = (item: MenuItemReview, field: string) => (item.low_confidence_fields ?? []).includes(field);

/** Applies one user edit. An edited field is no longer flagged. Numbers: empty/invalid/negative → null. */
export function editItem(item: MenuItemReview, field: string, raw: string): MenuItemReview {
  const next: MenuItemReview = { ...item, low_confidence_fields: (item.low_confidence_fields ?? []).filter((f) => f !== field) };
  if (NUMERIC_FIELDS.has(field)) {
    const s = raw.trim();
    const n = s === "" ? null : Number(s);
    next[field] = n !== null && Number.isFinite(n) && n >= 0 ? n : null;
  } else if (field === "name") {
    next.name = raw.slice(0, 120);
  } else {
    next[field] = raw.trim() === "" ? null : raw.slice(0, 200);
  }
  return next;
}

/** Items sent to verify_menu: named items only, at most 150 (backend limit). */
export const verifiableItems = (items: readonly MenuItemReview[]) =>
  items.filter((i) => i.name.trim().length > 0).slice(0, 150);

export const fieldValue = (item: MenuItemReview, field: string): string => {
  const v = item[field];
  return typeof v === "string" || typeof v === "number" ? String(v) : "";
};

const MENU_STEP_COPY: Record<string, string> = {
  prepare_pages: "Sending your photos",
  fast_read: "Taking a first look",
  extract_page: "Reading page",
  read_page: "Reading page",
  read_text: "Reading the menu text",
  review: "Ready for your check",
  match: "Finding nutrition sources",
  rank: "Ranking combos for your goal",
};

/** Copy for a real menu_review step name; unknown names show themselves. */
export function menuStepCopy(name: string): string {
  const n = pageOfStep(name);
  const key = n !== null ? name.replace(/_\d+$/, "") : name;
  const base = MENU_STEP_COPY[key] ?? key.replace(/_/g, " ");
  return n !== null ? `${base} ${n}` : base;
}
