import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { currentPosition, gpsAlreadyGranted, HOME_PICKS_KEY, putLocation } from "../../lib/personal/api";
import { CONSENT_CACHE_KEY, REFRESH_FLAG_KEY } from "../../lib/personal/locationView";

/**
 * App-open location refresh (B8: the client's app-open calls are GET /api/home-picks and optionally
 * PUT /api/me/location {}). Once per tab session and only if the user opted in on this device:
 * gps (+ permission already granted — never prompts) → {lat, lon}; ip_only → {}. Renders nothing.
 */
export default function LocationBoot() {
  const qc = useQueryClient();
  useEffect(() => {
    let consent: string | null = null;
    try {
      if (window.sessionStorage.getItem(REFRESH_FLAG_KEY)) return;
      window.sessionStorage.setItem(REFRESH_FLAG_KEY, "1");
      consent = window.localStorage.getItem(CONSENT_CACHE_KEY);
    } catch { return; }
    if (consent !== "gps" && consent !== "ip_only") return;
    (async () => {
      let pos: { lat: number; lon: number } | null = null;
      if (consent === "gps" && (await gpsAlreadyGranted())) pos = await currentPosition(8_000).catch(() => null);
      await putLocation(pos ? { lat: pos.lat, lon: pos.lon } : {});
      await qc.invalidateQueries({ queryKey: [...HOME_PICKS_KEY] });
    })().catch(() => undefined);                         // best effort; Home still uses the stored place
  }, []);
  return null;
}
