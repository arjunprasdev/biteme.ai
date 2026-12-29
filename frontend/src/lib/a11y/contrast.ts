/** F7 — WCAG 2.x contrast helpers used by the token audit test (tests/f7.test.mjs). */
export function hexToRgb(hex: string): [number, number, number] | null {
  const m = /^#?([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return null;
  const h = m[1].length === 3 ? m[1].split("").map((c) => c + c).join("") : m[1];
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)) as [number, number, number];
}

export function luminance([r, g, b]: [number, number, number]): number {
  const f = (c: number) => { const s = c / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}

export function contrast(a: string, b: string): number {
  const x = hexToRgb(a), y = hexToRgb(b);
  if (!x || !y) return NaN;
  const [hi, lo] = [luminance(x), luminance(y)].sort((p, q) => q - p);
  return (hi + 0.05) / (lo + 0.05);
}

/** Resolves `--name: value` pairs from a CSS text, following var(--other) chains. Non-hex values are skipped. */
export function readTokens(css: string): Record<string, string> {
  const raw: Record<string, string> = {};
  for (const m of css.matchAll(/--([a-z0-9-]+)\s*:\s*([^;}]+)/gi)) raw[m[1]] = m[2].trim();
  const out: Record<string, string> = {};
  const resolve = (k: string, depth = 0): string | null => {
    const v = raw[k];
    if (!v || depth > 8) return null;
    const ref = /^var\(--([a-z0-9-]+)\)$/i.exec(v);
    if (ref) return resolve(ref[1], depth + 1);
    return hexToRgb(v) ? v : null;
  };
  for (const k of Object.keys(raw)) { const v = resolve(k); if (v) out[k] = v; }
  return out;
}
