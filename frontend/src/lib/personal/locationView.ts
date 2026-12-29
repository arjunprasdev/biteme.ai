/**
 * F6 — location consent + city display (B8). Pure; no DOM.
 * PUT /api/me/location body (extra keys rejected): {consent?: gps|ip_only|none, city?, lat?, lon?}
 *   → {location: {...}, action: ActionResponse|null}. The location keys read here are the ones B8 stores in
 *   user_locations (city, state, country, region_key, source); any missing key is simply not shown.
 * Consent NULL (never asked) = profile only. IP needs consent gps or ip_only. GPS is matched to a launch-city
 * gazetteer (≤ BITEME_GPS_MATCH_KM, default 50 km) — a far fix falls back to IP/profile, never a guessed city.
 */

export type Consent = "gps" | "ip_only" | "none";
export const CONSENTS: Consent[] = ["gps", "ip_only", "none"];

export const CONSENT_COPY: Record<Consent, { title: string; detail: string }> = {
  gps: { title: "Use my phone's location", detail: "Rounded to about 1 km and matched to a nearby city. Also allows a network (IP) fallback." },
  ip_only: { title: "Network location only", detail: "A city-level estimate from your internet connection. No GPS." },
  none: { title: "Don't use my location", detail: "BiteMe.ai uses the home city in your profile. Stored location is removed." },
};

export interface PlaceView {
  city: string | null;
  state: string | null;
  country: string | null;
  region_key: string | null;
  source: string | null;        // gps | ip | profile
}

const isObj = (x: unknown): x is Record<string, unknown> => !!x && typeof x === "object" && !Array.isArray(x);
const str = (x: unknown): string | null => (typeof x === "string" && x.trim() ? x.trim() : null);

export const isConsent = (x: unknown): x is Consent => x === "gps" || x === "ip_only" || x === "none";

/** First valid consent among candidates (server values first, local cache last); null = never asked. */
export function consentFrom(...candidates: unknown[]): Consent | null {
  for (const c of candidates) if (isConsent(c)) return c;
  return null;
}

/** Reads `{location: {...}}`, an action result `{result: {location}}`, or the place itself. */
export function normalizeLocation(x: unknown): PlaceView | null {
  const loc = isObj(x) && isObj(x.location) ? x.location
    : isObj(x) && isObj(x.result) && isObj(x.result.location) ? x.result.location : x;
  if (!isObj(loc)) return null;
  const p: PlaceView = { city: str(loc.city), state: str(loc.state), country: str(loc.country),
    region_key: str(loc.region_key), source: str(loc.source) };
  return p.city || p.state || p.country || p.region_key ? p : null;
}

/** "Bengaluru, KA" · "KA, IN" · "IN" · region_key — whatever the server resolved, nothing invented. */
export function placeLine(p: PlaceView | null): string {
  if (!p) return "Not set";
  const parts = p.city ? [p.city, p.state] : p.state ? [p.state, p.country] : [p.country];
  const line = parts.filter((x): x is string => !!x).join(", ");
  return line || p.region_key || "Not set";
}

export function sourceLabel(src: string | null): string {
  switch (src) {
    case "gps": return "from your phone's location";
    case "ip": return "from your network (IP)";
    case "profile": return "from your profile";
    default: return src ? `from ${src}` : "";
  }
}

/** 2 decimals (~1 km) before anything leaves the device — the server stores the same rounding. */
export function roundCoord(n: number): number {
  return Math.round(n * 100) / 100;
}
export function validCoords(lat: unknown, lon: unknown): boolean {
  return typeof lat === "number" && typeof lon === "number" && Number.isFinite(lat) && Number.isFinite(lon)
    && lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180;
}

/** Body for PUT /api/me/location. Only the keys the server accepts (extra="forbid"). */
export function locationBody(o: { consent?: Consent; city?: string | null; lat?: number; lon?: number }): Record<string, unknown> {
  const b: Record<string, unknown> = {};
  if (o.consent) b.consent = o.consent;
  const city = o.city?.trim();
  if (city) b.city = city.slice(0, 80);
  if (validCoords(o.lat, o.lon)) { b.lat = roundCoord(o.lat as number); b.lon = roundCoord(o.lon as number); }
  return b;
}

export const CONSENT_CACHE_KEY = "biteme.location_consent";
export const REFRESH_FLAG_KEY = "biteme.location_refreshed";
