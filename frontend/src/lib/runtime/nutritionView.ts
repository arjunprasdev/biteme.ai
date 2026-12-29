import type { EventEnvelope, Nutrition, Provenance, SourceChipCard, SourceRef } from "./contracts";

export const PROVENANCE_LABELS: Record<Provenance, string> = {
  declared: "Restaurant-declared",
  indb: "INDB reference",
  usda: "USDA reference",
  web_published: "Published nutrition",
  derived: "Recipe-derived",
  demo: "Demo value",
  estimate: "Estimate",
  user: "You entered",
};

export const metrics = [
  ["kcal", "Energy", "kcal"],
  ["protein_g", "Protein", "g"],
  ["carbs_g", "Carbs", "g"],
  ["fat_g", "Fat", "g"],
  ["fibre_g", "Fibre", "g"],
  ["sugar_g", "Sugar", "g"],
  ["sodium_mg", "Sodium", "mg"],
  ["sfa_g", "Saturated fat", "g"],
] as const;

export type MetricKey = (typeof metrics)[number][0];
export const NOT_AVAILABLE = "Not available";

const isAmount = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x) && x >= 0;
const numberFormat = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 1 });
const SOURCELESS: readonly Provenance[] = ["user", "demo", "estimate"];

export function safeSourceUrl(url?: string | null): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return (u.protocol === "https:" || u.protocol === "http:") && !u.username && !u.password ? u.href : null;
  } catch {
    return null;
  }
}

function sameSources(a: readonly SourceRef[], b: readonly SourceRef[]): boolean {
  return a.length === b.length && a.every((s, i) => s.title === b[i].title && (s.url ?? null) === (b[i].url ?? null)
    && (s.source_id ?? null) === (b[i].source_id ?? null));
}

/** The backend's place-aware chip label, only while it still describes these exact numbers. */
export function sourceLabel(n: Nutrition, chip?: SourceChipCard | null): string {
  if (chip && chip.label.trim() && chip.provenance === n.provenance && sameSources(chip.sources ?? [], n.sources ?? [])) {
    return chip.label;
  }
  return PROVENANCE_LABELS[n.provenance] ?? "Source unavailable";
}

/** Server ranges for provisional values; "≈" for provisional points; null stays unknown (never 0). */
export function metricText(n: Nutrition, key: MetricKey): string {
  const r = n.range?.[key];
  if (n.status === "provisional" && Array.isArray(r) && isAmount(r[0]) && isAmount(r[1]) && r[0] <= r[1]) {
    return `${numberFormat.format(r[0])}–${numberFormat.format(r[1])}`;
  }
  const v = n[key];
  return isAmount(v) ? `${n.status === "provisional" ? "≈ " : ""}${numberFormat.format(v)}` : NOT_AVAILABLE;
}

function isValidFinal(x: unknown, resolutionId: number): x is Nutrition {
  if (!x || typeof x !== "object") return false;
  const n = x as Partial<Nutrition>;
  if (n.status !== "final" || n.resolution_id !== resolutionId) return false;
  if (!isAmount(n.kcal) || typeof n.confidence !== "number" || !(n.confidence >= 0 && n.confidence <= 1)) return false;
  if (typeof n.provenance !== "string" || !Object.prototype.hasOwnProperty.call(PROVENANCE_LABELS, n.provenance)) return false;
  if (!Array.isArray(n.sources) || n.sources.some((s) => !s || typeof s.title !== "string" || !s.title.trim())) return false;
  if (!SOURCELESS.includes(n.provenance) && n.sources.length === 0) return false;
  for (const [key] of metrics) {
    const v = n[key];
    if (v != null && !isAmount(v)) return false;
  }
  return true;
}

/**
 * Applies `value.upgraded {resolution_id, nutrition}` to a provisional value: the whole Nutrition object is
 * replaced (numbers and sources together) only for the same resolution and a valid final payload.
 * A final value is never changed. Presentation only — logs and combo totals stay server-authoritative.
 */
export function applyUpgrades(initial: Nutrition, events: readonly EventEnvelope[]): Nutrition {
  const id = initial.resolution_id;
  if (initial.status !== "provisional" || id == null) return initial;
  let current = initial;
  for (const e of events) {
    if (e.type !== "value.upgraded" || e.data.resolution_id !== id) continue;
    const candidate = e.data.nutrition;
    if (isValidFinal(candidate, id)) current = candidate;
  }
  return current;
}
