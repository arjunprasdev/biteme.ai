import { useEffect, useState, type ChangeEvent, type FormEvent } from "react";
import BlobMascot from "../../components/voice/BlobMascot";
import VoiceCards from "../../components/voice/VoiceCards";
import "../../components/voice/voice.css";
import { RUNTIME_ENABLED } from "../../lib/runtime/flags";
import { LANGUAGES, languageLabel, liveUndo, mascotState, turnText } from "../../lib/voice/protocol";
import { useVoiceSession } from "../../lib/voice/useVoiceSession";

const STATE_COPY = { idle: "Tap the mic and talk", listening: "Listening…", thinking: "Thinking…", speaking: "Speaking — talk to interrupt" };

/** Launcher + Voice Lounge (Aurora, light). Mounted once next to RuntimeFoundation; hidden when the flag is off. */
export default function VoiceLounge() {
  if (!RUNTIME_ENABLED) return null;
  return <Lounge />;
}

function Lounge() {
  const v = useVoiceSession();
  const [open, setOpen] = useState(false);
  const [mini, setMini] = useState(false);
  const [text, setText] = useState("");
  const [now, setNow] = useState(() => Date.now());
  const s = v.state;
  const mstate = mascotState(s, v.micOpen);
  const last = s.turns[s.turns.length - 1];
  const undo = liveUndo(s, now);

  useEffect(() => { v.onNavigate(() => setMini(true)); return () => v.onNavigate(null); }, []);
  useEffect(() => {
    if (!s.undo.length) return;
    const t = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(t);
  }, [s.undo.length]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { v.bargeIn(); setMini(true); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const launch = () => { setOpen(true); setMini(false); v.connect(); };
  const close = () => { v.disconnect(); setOpen(false); setMini(false); };
  const submit = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); v.sendText(text); setText(""); };
  const voiceOk = !v.fallback && s.stt && !v.micError;

  if (!open) {
    return (
      <button type="button" className="vl-fab" aria-label="Open Voice Lounge" onClick={launch}>
        <BlobMascot state="idle" micLevel={() => 0} ttsLevel={() => 0} size={44} />
      </button>
    );
  }

  if (mini) {
    return (
      <div className="vl-mini" role="region" aria-label="Voice Lounge (minimised)">
        <button type="button" className="vl-mini-open" onClick={() => setMini(false)} aria-label="Expand Voice Lounge">
          <BlobMascot state={mstate} micLevel={v.micLevel} ttsLevel={v.ttsLevel} size={40} />
          <span aria-live="polite">{s.speaking?.text || (last ? turnText(last) : "") || STATE_COPY[mstate]}</span>
        </button>
        {s.speaking && <button type="button" className="btn" onClick={v.bargeIn}>Stop</button>}
        {undo.map((u) => <button key={u.action_id} type="button" className="vl-undo" onClick={() => void v.undo(u.action_id)}>{u.label}</button>)}
      </div>
    );
  }

  return (
    <div className="vl-lounge" role="dialog" aria-modal="true" aria-label="Voice Lounge">
      <div className="vl-aurora" aria-hidden="true" />
      <header className="vl-top">
        <label className="vl-lang">
          <span className="vl-sr">Language</span>
          <select value={s.autoLanguage ? "auto" : s.language} onChange={(e: ChangeEvent<HTMLSelectElement>) => v.setLanguage(e.target.value)}>
            {LANGUAGES.map((l) => <option key={l.code} value={l.code}>{l.code === "auto" ? `Auto · ${languageLabel(s.language)}` : l.label}</option>)}
          </select>
        </label>
        <span className={`vl-conn vl-${s.conn}`}>{s.conn === "ready" ? "Live" : s.conn === "connecting" ? "Connecting…" : v.fallback ? "Text mode" : s.conn}</span>
        <button type="button" className="btn" onClick={() => setMini(true)}>Minimise</button>
        <button type="button" className="btn" onClick={close} aria-label="Close Voice Lounge">Close</button>
      </header>

      <main className="vl-stage">
        <button type="button" className="vl-mascot-btn" aria-label={s.speaking ? "Stop speaking" : v.micOpen ? "Mute microphone" : "Start talking"}
          onClick={() => (s.speaking ? v.bargeIn() : v.micOpen ? v.stopMic() : void v.startMic())}>
          <BlobMascot state={mstate} micLevel={v.micLevel} ttsLevel={v.ttsLevel} />
        </button>
        <p className="vl-state" aria-live="polite">{STATE_COPY[mstate]}</p>
        {s.userPartial && <p className="vl-caption vl-partial">{s.userPartial}</p>}

        <div className="vl-turns" aria-live="polite">
          {s.turns.slice(-4).map((t) => (
            <article key={t.key} className="vl-turn">
              {t.user && <p className="vl-caption vl-user">{t.user}{t.userLang && t.userLang !== "en-IN" ? <span className="vl-lang-tag">{languageLabel(t.userLang)}</span> : null}</p>}
              {t.ack && !turnText(t) && <p className="vl-ack">{t.ack}</p>}
              {turnText(t) && <p className="vl-caption vl-bot">{turnText(t)}</p>}
              {t.status === "interrupted" && <p className="vl-note">Stopped.</p>}
              {t.status === "failed" && <p className="vl-note" role="alert">{t.error ?? "Something went wrong."}</p>}
              <VoiceCards cards={t.cards} />
            </article>
          ))}
        </div>

        {s.confirm && (
          <div className="vl-confirm" role="alertdialog" aria-label="Confirm">
            <p>{s.confirm.prompt}</p>
            <button type="button" className="btn btn-primary" onClick={() => v.confirm(true)}>Yes</button>
            <button type="button" className="btn" onClick={() => v.confirm(false)}>No</button>
          </div>
        )}
        {undo.length > 0 && (
          <div className="vl-undos">
            {undo.map((u) => (
              <button key={u.action_id} type="button" className="vl-undo" onClick={() => void v.undo(u.action_id)}>
                {u.label} · Undo <span aria-hidden="true">({Math.max(0, Math.ceil((u.expires_at - now) / 1000))}s)</span>
              </button>
            ))}
            <span className="vl-hint">or say “undo”</span>
          </div>
        )}
      </main>

      <footer className="vl-bottom">
        {(v.micError || s.error || !voiceOk) && (
          <p className="vl-note" role="status">
            {v.micError ?? s.error?.message ?? (v.fallback ? "Voice isn't connected — typing still works." : "Speech isn't available — type instead.")}
          </p>
        )}
        <form className="vl-type" onSubmit={submit}>
          <input className="input" value={text} maxLength={1000} placeholder="Type to BiteMe.ai…" aria-label="Message"
            onChange={(e: ChangeEvent<HTMLInputElement>) => setText(e.target.value)} />
          <button type="submit" className="btn btn-primary" disabled={!text.trim()}>Send</button>
          {voiceOk && (
            <button type="button" className={`btn vl-mic${v.micOpen ? " on" : ""}`} aria-pressed={v.micOpen}
              onClick={() => (v.micOpen ? v.stopMic() : void v.startMic())}>{v.micOpen ? "Mic on" : "Mic"}</button>
          )}
        </form>
      </footer>
    </div>
  );
}
