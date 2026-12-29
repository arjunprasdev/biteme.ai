import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import Mascot from "../../components/mascot/Mascot";
import VoiceCards from "../../components/voice/VoiceCards";
import "../../components/voice/voice.css";
import { useFocusTrap, useTurnAnnouncer } from "../../lib/a11y/hooks";
import { LANGUAGES, languageLabel, liveUndo, mascotState, turnText, type MascotState } from "../../lib/voice/protocol";
import { useVoiceSession } from "../../lib/voice/useVoiceSession";

const STATE_COPY: Record<MascotState, string> = {
  idle: "Tap BiteMe.ai and talk", listening: "Listening…", thinking: "Thinking…", speaking: "Speaking — talk to interrupt",
};

/** Feeds the brand mascot's LevelRef from the session's real mic / TTS levels (no synthetic motion). */
function useLevel(state: MascotState, mic: () => number, tts: () => number) {
  const level = useRef({ current: 0 });
  useEffect(() => {
    let raf = 0;
    const tick = () => {
      level.current.current = state === "speaking" ? tts() : state === "listening" ? mic() : 0;
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [state, mic, tts]);
  return level.current;
}

/** F5 Voice Lounge (Aurora, light) — F7: brand mascot, focus trap/restore, finished replies announced once. */
export default function LoungeView({ openRequest }: { openRequest: number }) {
  const v = useVoiceSession();
  const [open, setOpen] = useState(false);
  const [mini, setMini] = useState(false);
  const [text, setText] = useState("");
  const [now, setNow] = useState(() => Date.now());
  const dialog = useRef<HTMLDivElement | null>(null);
  const s = v.state;
  const mstate = mascotState(s, v.micOpen);
  const level = useLevel(mstate, v.micLevel, v.ttsLevel);
  const last = s.turns[s.turns.length - 1];
  const undo = liveUndo(s, now);

  useEffect(() => { setOpen(true); setMini(false); v.connect(); }, [openRequest]);
  useEffect(() => { v.onNavigate(() => setMini(true)); return () => v.onNavigate(null); }, []);
  useEffect(() => {
    if (!s.undo.length) return;
    const t = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(t);
  }, [s.undo.length]);
  useEffect(() => {
    if (!open || mini) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { v.bargeIn(); setMini(true); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, mini]);
  useFocusTrap(dialog, open && !mini, { modal: true });
  useTurnAnnouncer(s.turns.map((t) => ({ key: t.key, status: t.status, text: turnText(t), error: t.error, cards: t.cards.length, typed: t.typed })), true);

  const close = () => { v.disconnect(); setOpen(false); setMini(false); };
  const submit = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); v.sendText(text); setText(""); };
  const voiceOk = !v.fallback && s.stt && !v.micError;

  if (!open) return null;

  if (mini) {
    return (
      <div className="vl-mini" role="region" aria-label="Voice Lounge (minimised)">
        <button type="button" className="vl-mini-open" onClick={() => setMini(false)} aria-label="Expand Voice Lounge">
          <Mascot mode={mstate} level={level} size={40} />
          <span>{s.speaking?.text || (last ? turnText(last) : "") || STATE_COPY[mstate]}</span>
        </button>
        {s.speaking && <button type="button" className="btn" onClick={v.bargeIn}>Stop</button>}
        {undo.map((u) => <button key={u.action_id} type="button" className="vl-undo" onClick={() => void v.undo(u.action_id)}>{u.label} · Undo</button>)}
        <button type="button" className="btn" onClick={close} aria-label="Close Voice Lounge">Close</button>
      </div>
    );
  }

  return (
    <div ref={dialog} className="vl-lounge" role="dialog" aria-modal="true" aria-labelledby="vl-title" tabIndex={-1}>
      <div className="vl-aurora" aria-hidden="true" />
      <header className="vl-top">
        <h2 id="vl-title" className="f7-sr">BiteMe.ai Voice Lounge</h2>
        <label className="vl-lang">
          <span className="f7-sr">Language</span>
          <select value={s.autoLanguage ? "auto" : s.language} onChange={(e: ChangeEvent<HTMLSelectElement>) => v.setLanguage(e.target.value)}>
            {LANGUAGES.map((l) => <option key={l.code} value={l.code}>{l.code === "auto" ? `Auto · ${languageLabel(s.language)}` : l.label}</option>)}
          </select>
        </label>
        <span className={`vl-conn vl-${s.conn}`} role="status">{s.conn === "ready" ? "Live" : s.conn === "connecting" ? "Connecting…" : v.fallback ? "Text mode" : s.conn}</span>
        <button type="button" className="btn" onClick={() => setMini(true)}>Minimise</button>
        <button type="button" className="btn" onClick={close} aria-label="Close Voice Lounge">Close</button>
      </header>

      <div className="vl-stage">
        <button type="button" className="vl-mascot-btn" aria-label={s.speaking ? "Stop speaking" : v.micOpen ? "Mute microphone" : "Start talking"}
          onClick={() => (s.speaking ? v.bargeIn() : v.micOpen ? v.stopMic() : void v.startMic())}>
          <Mascot mode={mstate} level={level} size={168} />
        </button>
        <p className="vl-state" aria-live="polite">{STATE_COPY[mstate]}</p>
        {s.userPartial && <p className="vl-caption vl-partial" aria-hidden="true">{s.userPartial}</p>}

        <div className="vl-turns" role="log" aria-live="off" aria-label="Conversation">
          {s.turns.slice(-4).map((t) => (
            <article key={t.key} className="vl-turn">
              {t.user && <p className="vl-caption vl-user"><span className="f7-sr">You: </span>{t.user}{t.userLang && t.userLang !== "en-IN" ? <span className="vl-lang-tag">{languageLabel(t.userLang)}</span> : null}</p>}
              {t.ack && !turnText(t) && <p className="vl-ack">{t.ack}</p>}
              {turnText(t) && <p className="vl-caption vl-bot"><span className="f7-sr">BiteMe.ai: </span>{turnText(t)}</p>}
              {t.status === "interrupted" && <p className="vl-note">Stopped.</p>}
              {t.status === "failed" && <p className="vl-note" role="alert">{t.error ?? "Something went wrong."}</p>}
              <VoiceCards cards={t.cards} />
            </article>
          ))}
        </div>

        {s.confirm && (
          <div className="vl-confirm" role="alertdialog" aria-labelledby="vl-confirm-q">
            <p id="vl-confirm-q">{s.confirm.prompt}</p>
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
      </div>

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
