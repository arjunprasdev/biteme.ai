import { useEffect, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { currentPosition, getMe, HOME_PICKS_KEY, ME_KEY, putLocation, undoAction } from "../../lib/personal/api";
import {
  consentFrom, CONSENT_CACHE_KEY, CONSENT_COPY, CONSENTS, normalizeLocation, placeLine, sourceLabel,
  type Consent, type PlaceView,
} from "../../lib/personal/locationView";
import { errorText, undoFrom, type UndoChip } from "../../lib/personal/memoryView";
import UndoChips from "./UndoChips";

const cached = (): unknown => { try { return window.localStorage.getItem(CONSENT_CACHE_KEY); } catch { return null; } };
const cache = (c: Consent | null) => {
  try { if (c) window.localStorage.setItem(CONSENT_CACHE_KEY, c); else window.localStorage.removeItem(CONSENT_CACHE_KEY); } catch { /* ignore */ }
};
const profileOf = (me: unknown): Record<string, unknown> => {
  const p = me && typeof me === "object" ? (me as { profile?: unknown }).profile : null;
  return p && typeof p === "object" ? (p as Record<string, unknown>) : {};
};

/**
 * Location consent (GPS · network only · none) and the city BiteMe.ai is using. Consent is stored server-side
 * (profiles.location_consent via set_location, undoable); the device copy only fills the UI while loading and
 * gates the app-open refresh (LocationBoot).
 */
export default function LocationPanel() {
  const qc = useQueryClient();
  const me = useQuery({ queryKey: [...ME_KEY], queryFn: getMe, staleTime: 60_000 });
  const [consent, setConsent] = useState<Consent | null>(null);
  const [place, setPlace] = useState<PlaceView | null>(null);
  const [busy, setBusy] = useState<Consent | "city" | "load" | null>("load");
  const [err, setErr] = useState<string | null>(null);
  const [city, setCity] = useState("");
  const [undo, setUndo] = useState<UndoChip[]>([]);
  const prof = profileOf(me.data);
  const shown = consent ?? consentFrom(prof.location_consent, cached());

  useEffect(() => {                                    // keep the device copy in step with the server value
    const server = consentFrom(prof.location_consent);
    if (server && server !== cached()) cache(server);
  }, [prof.location_consent]);

  const invalidate = () => Promise.all([qc.invalidateQueries({ queryKey: [...HOME_PICKS_KEY] }), qc.invalidateQueries({ queryKey: [...ME_KEY] })]);
  const after = async (r: unknown, c: Consent) => {
    const p = normalizeLocation(r);
    if (p) setPlace(p);
    setConsent(c); cache(c);
    const chip = undoFrom(r);
    if (chip) setUndo((u) => [...u.filter((x) => x.action_id !== chip.action_id), chip]);
    await invalidate();
  };

  useEffect(() => {                                    // read-only refresh: {} never changes consent
    let live = true;
    putLocation({}).then((r) => { if (live) setPlace(normalizeLocation(r)); })
      .catch((e: unknown) => { if (live) setErr(errorText(e, "Couldn't load your location.")); })
      .finally(() => { if (live) setBusy(null); });
    return () => { live = false; };
  }, []);

  const choose = async (c: Consent) => {
    setBusy(c); setErr(null);
    try {
      if (c === "gps") {
        const pos = await currentPosition();             // browser first; consent is saved only if a fix arrives
        await after(await putLocation({ consent: "gps", lat: pos.lat, lon: pos.lon }), "gps");
      } else {
        await after(await putLocation({ consent: c }), c);
      }
    } catch (e) {
      setErr(errorText(e));
    } finally { setBusy(null); }
  };

  const saveCity = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!city.trim()) return;
    setBusy("city"); setErr(null);
    try {
      await after(await putLocation({ city }), shown ?? "none");   // server keeps consent; never asked → none
      setCity("");
    } catch (x) { setErr(errorText(x)); } finally { setBusy(null); }
  };

  const onUndo = async (c: UndoChip) => {
    setUndo((u) => u.filter((x) => x.action_id !== c.action_id));
    try {
      await undoAction(c.action_id);                     // restores the previous consent, home city and place
      setConsent(null); cache(null);
      setPlace(normalizeLocation(await putLocation({})));
      await invalidate();
    } catch (x) { setErr(errorText(x, "Couldn't undo.")); }
  };

  return (
    <section className="card pm-section" aria-labelledby="pm-loc-h">
      <h2 id="pm-loc-h">Your location</h2>
      <p className="pm-place" aria-live="polite">
        {busy === "load" ? "Checking…" : <>BiteMe.ai is using <strong>{placeLine(place)}</strong>{place?.source ? <span className="pm-muted"> {sourceLabel(place.source)}</span> : null}</>}
      </p>
      <p className="pm-muted">It helps pick local dishes and the matching food database. Place never hides a dish.</p>
      <fieldset className="pm-consent">
        <legend>{shown ? "Location setting" : "Choose how BiteMe.ai may use your location"}</legend>
        {CONSENTS.map((c) => (
          <label key={c} className={`pm-opt${shown === c ? " pm-on" : ""}`}>
            <input type="radio" name="pm-consent" value={c} checked={shown === c} disabled={busy !== null && busy !== "load"}
              onChange={() => void choose(c)} />
            <span><strong>{CONSENT_COPY[c].title}</strong>{busy === c ? " — saving…" : ""}<span className="pm-muted">{CONSENT_COPY[c].detail}</span></span>
          </label>
        ))}
      </fieldset>
      {shown === "gps" && place && place.source && place.source !== "gps" && (
        <p className="pm-muted">Your position wasn't close to a city BiteMe.ai knows yet, so it used {place.source === "ip" ? "your network" : "your profile"} instead.</p>
      )}
      <form className="pm-add" onSubmit={(e: FormEvent<HTMLFormElement>) => void saveCity(e)}>
        <label htmlFor="pm-city" className="pm-sr">Home city</label>
        <input id="pm-city" value={city} maxLength={80}
          placeholder={typeof prof.home_city === "string" && prof.home_city ? `Home city: ${prof.home_city}` : "Set your home city"}
          onChange={(e: { target: HTMLInputElement }) => setCity(e.target.value)} />
        <button type="submit" className="btn" disabled={busy !== null || !city.trim()}>Save city</button>
      </form>
      {err && <p className="pm-err" role="alert">{err}</p>}
      <UndoChips chips={undo} onUndo={(c) => void onUndo(c)} onExpire={(id) => setUndo((u) => u.filter((x) => x.action_id !== id))} />
    </section>
  );
}
