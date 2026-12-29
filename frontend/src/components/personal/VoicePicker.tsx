import { useState } from "react";
import { chooseVoice, currentVoice, voiceCatalog } from "../../lib/personal/voicePrefs";

const ENV = import.meta.env as Record<string, string | undefined>;

/** Voice for Voice Lounge replies. Applies from the next reply (an open lounge re-sends `start` with voice_id). */
export default function VoicePicker() {
  const options = voiceCatalog(ENV);
  const [sel, setSel] = useState<string | null>(() => currentVoice());
  const [saved, setSaved] = useState(false);
  const pick = (id: string | null) => { setSel(chooseVoice(id)); setSaved(true); };
  return (
    <section className="card pm-section" aria-labelledby="pm-voice-h">
      <h2 id="pm-voice-h">BiteMe.ai's voice</h2>
      <p className="pm-muted">Used in the Voice Lounge from the next reply. Every voice can speak every supported language. Saved on this device.</p>
      <fieldset className="pm-consent">
        <legend className="pm-sr">Voice</legend>
        {options.map((o) => (
          <label key={o.id ?? "auto"} className={`pm-opt${sel === o.id ? " pm-on" : ""}`}>
            <input type="radio" name="pm-voice" checked={sel === o.id} onChange={() => pick(o.id)} />
            <span><strong>{o.label}</strong><span className="pm-muted">{o.detail}</span></span>
          </label>
        ))}
      </fieldset>
      {saved && <p className="pm-ok" role="status">Saved. Open the Voice Lounge to hear it.</p>}
    </section>
  );
}
