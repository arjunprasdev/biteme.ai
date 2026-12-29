import { useEffect, useRef, useState, type FormEvent } from "react";
import VoiceCards from "../../components/voice/VoiceCards";
import "../../components/voice/voice.css";
import { useFocusTrap, useTurnAnnouncer } from "../../lib/a11y/hooks";
import { useAssistant } from "../../lib/assistant/useAssistant";
import { LANGUAGES, liveUndo, turnText } from "../../lib/voice/protocol";
import { navigateApp } from "../../lib/voice/useVoiceSession";

/** F6 text assistant panel (lazy chunk). F7: focus restore to "Ask", replies announced once when finished,
 * the streaming log is aria-live="off", the undo countdown is not re-read. */
export default function AssistantView() {
  const [open, setOpen] = useState(true);   // mounted by the first "Ask" tap
  const [text, setText] = useState("");
  const [now, setNow] = useState(() => Date.now());
  const a = useAssistant(() => setOpen(false));
  const s = a.state;
  const undo = liveUndo(s, now);
  const end = useRef<HTMLDivElement | null>(null);
  const input = useRef<HTMLTextAreaElement | null>(null);
  const panel = useRef<HTMLElement | null>(null);
  const fab = useRef<HTMLButtonElement | null>(null);
  const wasOpen = useRef(open);

  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [s.turns.length, open, s.turns[s.turns.length - 1]]);
  useEffect(() => {
    if (!s.undo.length) return;
    const t = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(t);
  }, [s.undo.length]);
  useEffect(() => { if (!open && wasOpen.current) fab.current?.focus(); wasOpen.current = open; }, [open]);
  useFocusTrap(panel, open, { modal: false, initial: () => input.current });
  useTurnAnnouncer(s.turns.map((t) => ({ key: t.key, status: t.status, text: turnText(t), error: t.error, cards: t.cards.length, typed: true })), false);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const submit = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); if (a.busy) return; a.send(text); setText(""); };

  if (!open) {
    return <button ref={fab} type="button" className="as-fab" aria-label="Ask BiteMe.ai (text)" onClick={() => setOpen(true)}>Ask</button>;
  }
  return (
    <aside ref={panel} className="as-panel" role="dialog" aria-modal="false" aria-labelledby="as-title" tabIndex={-1}>
      <header className="as-top">
        <h2 id="as-title">Ask BiteMe.ai</h2>
        <label className="f7-sr" htmlFor="as-lang">Reply language</label>
        <select id="as-lang" value={a.language} onChange={(e: { target: HTMLSelectElement }) => a.setLanguage(e.target.value)}>
          {LANGUAGES.filter((l) => l.code !== "auto").map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
        </select>
        <button type="button" className="pm-link" onClick={a.reset} disabled={a.busy}>New chat</button>
        <button type="button" className="as-close" aria-label="Close Ask BiteMe.ai" onClick={() => setOpen(false)}><span aria-hidden="true">×</span></button>
      </header>
      <div className="as-log" role="log" aria-live="off" aria-label="Conversation">
        {s.turns.length === 0 && (
          <div className="as-empty">
            <p>Ask what to eat, log a meal, or tell BiteMe.ai a preference — e.g. “I don't eat paneer”.</p>
            <button type="button" className="pm-link" onClick={() => { navigateApp("/you"); setOpen(false); }}>See what BiteMe.ai remembers</button>
          </div>
        )}
        {s.turns.map((t) => {
          const reply = turnText(t);
          return (
            <div key={t.key} className="as-turn">
              {t.user && <p className="as-user"><span className="f7-sr">You: </span>{t.user}</p>}
              {(t.ack || reply || t.cards.length > 0 || t.status === "thinking" || t.error) && (
                <div className="as-bot">
                  {t.ack && !reply && <p className="pm-muted">{t.ack}</p>}
                  {reply && <p><span className="f7-sr">BiteMe.ai: </span>{reply}</p>}
                  {t.cards.length > 0 && <VoiceCards cards={t.cards} />}
                  {t.status === "thinking" && t.step && <p className="pm-muted as-working">Working on it…</p>}
                  {t.status === "interrupted" && <p className="pm-muted">Cancelled.</p>}
                  {t.error && <p className="pm-err" role="alert">{t.error}</p>}
                </div>
              )}
            </div>
          );
        })}
        {s.confirm && (
          <div className="as-confirm" role="alertdialog" aria-labelledby="as-confirm-q">
            <p id="as-confirm-q">{s.confirm.prompt}</p>
            <button type="button" className="btn pm-danger-btn" onClick={() => a.confirm(true)}>Yes, do it</button>
            <button type="button" className="btn pm-ghost" onClick={() => a.confirm(false)}>No</button>
          </div>
        )}
        {s.error && s.error.code === "undo_failed" && <p className="pm-err" role="alert">{s.error.message}</p>}
        <div ref={end} />
      </div>
      {undo.length > 0 && (
        <div className="pm-undo">
          {undo.map((u) => (
            <button key={u.action_id} type="button" className="pm-undo-chip" onClick={() => a.undo(u.action_id)}>
              {u.label} · Undo <span className="pm-muted" aria-hidden="true">{Math.max(1, Math.ceil((u.expires_at - now) / 1000))}s</span>
            </button>
          ))}
        </div>
      )}
      <form className="as-form" onSubmit={submit}>
        <label htmlFor="as-in" className="f7-sr">Message</label>
        <textarea id="as-in" ref={input} rows={2} maxLength={1000} value={text} placeholder="Type a message"
          onChange={(e: { target: HTMLTextAreaElement }) => setText(e.target.value)}
          onKeyDown={(e: { key: string; shiftKey: boolean; preventDefault(): void }) => {
            if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (!a.busy) { a.send(text); setText(""); } }
          }} />
        <button type="submit" className="btn" disabled={a.busy || !text.trim()}>{a.busy ? <span aria-label="Sending">…</span> : "Send"}</button>
      </form>
    </aside>
  );
}
