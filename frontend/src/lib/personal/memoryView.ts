/**
 * F6 — pure view logic for "What BiteMe.ai remembers" and Habit Garden patterns (B8 user_memory).
 * Wire shapes (backend app/actions/handlers/personal.py `_fact_out`, app/api/v3/personal.py):
 *   GET /api/memory?include=active|all → {facts: Fact[]}   (all = also rejected inferences)
 *   PUT /api/memory/{id} {text} (stated only, one fact) | {status: active|rejected} (inferred only) → {fact}
 *   DELETE /api/memory/{id} = action forget_preference → action response with an `undo` card
 *   POST /api/actions/remember_preference {fact} → {result: {facts: Fact[]}, undo}
 * No DOM here (node --test).
 */

export interface MemoryFact {
  id: string;
  kind: string;                 // stated | inferred
  fact_key: string;             // note:… (unparsed), pattern:… (inferred), other typed keys from the B8 parser
  text: string;
  value: unknown;
  confidence: number | null;
  source: string | null;
  status: string;               // active | rejected (deleted never listed)
  evidence_count: number;
  updated_at: string | null;
}

export interface MemoryGroups {
  stated: MemoryFact[];         // parsed stated facts → used by recommendations (hard filters / likes)
  notes: MemoryFact[];          // stated but unparsed (note:…) → kept, shown, never used for ranking
  patterns: MemoryFact[];       // inferred pattern:* facts, active
  rejected: MemoryFact[];       // inferred pattern:* facts the user said "not me" to
  learned: MemoryFact[];        // other inferred facts (active) — reject only
}

export interface UndoChip { action_id: string; label: string; expires_at: number }

export const UNDO_UI_MS = 10_000;
export const FACT_MAX = 300;

const isObj = (x: unknown): x is Record<string, unknown> => !!x && typeof x === "object" && !Array.isArray(x);
const str = (x: unknown): string | null => (typeof x === "string" && x ? x : null);

export function normalizeFact(x: unknown): MemoryFact | null {
  if (!isObj(x)) return null;
  const id = str(x.id), key = str(x.fact_key), text = typeof x.text === "string" ? x.text : null;
  if (!id || !key || text === null) return null;
  const conf = typeof x.confidence === "number" && Number.isFinite(x.confidence) ? x.confidence : null;
  const ev = typeof x.evidence_count === "number" && Number.isFinite(x.evidence_count) ? Math.max(0, Math.floor(x.evidence_count)) : 0;
  return { id, kind: str(x.kind) ?? "stated", fact_key: key, text, value: x.value ?? null, confidence: conf,
    source: str(x.source), status: str(x.status) ?? "active", evidence_count: ev, updated_at: str(x.updated_at) };
}

/** Accepts {facts: […]}, {fact: {…}}, a bare array or a single fact. Malformed entries are dropped. */
export function normalizeFacts(x: unknown): MemoryFact[] {
  const list = Array.isArray(x) ? x : isObj(x) && Array.isArray(x.facts) ? x.facts : isObj(x) && isObj(x.fact) ? [x.fact] : [x];
  return list.map(normalizeFact).filter((f): f is MemoryFact => f !== null);
}

export const isPattern = (f: MemoryFact) => f.kind === "inferred" && f.fact_key.startsWith("pattern:");
export const isNote = (f: MemoryFact) => f.fact_key.startsWith("note:");

/** Groups facts; keeps server order inside each group (server: kind desc, updated_at desc). */
export function groupFacts(facts: MemoryFact[]): MemoryGroups {
  const g: MemoryGroups = { stated: [], notes: [], patterns: [], rejected: [], learned: [] };
  for (const f of facts) {
    if (f.status === "deleted") continue;
    if (f.kind === "inferred") {
      if (isPattern(f)) (f.status === "rejected" ? g.rejected : g.patterns).push(f);
      else if (f.status === "active") g.learned.push(f);
    } else if (f.status === "active") {
      (isNote(f) ? g.notes : g.stated).push(f);
    }
  }
  return g;
}

const KIND_LABEL: Record<string, string> = {
  allergy: "Allergy", allergies: "Allergy", dislike: "Avoid", avoid: "Avoid", avoids: "Avoid", diet: "Diet",
  like: "Likes", likes: "Likes", pref: "Preference", preference: "Preference", goal: "Goal", note: "Note",
  pattern: "Pattern",
};
/** Short label from the fact_key prefix (before ':'); unknown prefixes are shown as written, never guessed. */
export function factLabel(fact_key: string): string {
  const p = (fact_key.split(":")[0] || fact_key).toLowerCase();
  return KIND_LABEL[p] ?? p.replace(/_/g, " ");
}

/** Evidence copy for an inferred pattern — only the count the server reports. */
export function evidenceLine(f: MemoryFact): string {
  if (f.evidence_count <= 0) return "No linked meals reported";
  return `Based on ${f.evidence_count} logged meal${f.evidence_count === 1 ? "" : "s"}`;
}

export function validateFactText(t: string): string | null {
  const s = t.trim();
  if (!s) return "Type what BiteMe.ai should remember.";
  if (s.length > FACT_MAX) return `Keep it under ${FACT_MAX} characters.`;
  return null;
}

/** Optimistic status change for a pattern (accept ⇄ reject). */
export function withStatus(facts: MemoryFact[], id: string, status: "active" | "rejected"): MemoryFact[] {
  return facts.map((f) => (f.id === id ? { ...f, status } : f));
}

/** Undo card from an action response: top-level `undo`, or nested under `action` (PUT /api/me/location). */
export function undoFrom(resp: unknown, now = Date.now()): UndoChip | null {
  if (!isObj(resp)) return null;
  const c = isObj(resp.undo) ? resp.undo : isObj(resp.action) && isObj(resp.action.undo) ? resp.action.undo : null;
  const id = c ? str(c.action_id) : null;
  if (!c || !id) return null;
  const server = str(c.expires_at) ? Date.parse(c.expires_at as string) : NaN;
  return { action_id: id, label: str(c.label) ?? "Undo", expires_at: Math.min(now + UNDO_UI_MS, Number.isFinite(server) ? server : Infinity) };
}

/** Readable message from an F1 RuntimeError / Error / unknown. */
export function errorText(err: unknown, fallback = "Something went wrong — try again."): string {
  if (err instanceof Error && err.message) return err.message;
  if (isObj(err) && isObj(err.error)) return str(err.error.message) ?? fallback;
  return fallback;
}
