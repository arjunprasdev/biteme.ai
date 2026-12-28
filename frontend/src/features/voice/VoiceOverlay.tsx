import { useJourney } from "../../lib/journey";
import { english } from "../../i18n/en";
import { Mic, Square } from "lucide-react";
import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import EnvelopeView from "../../components/Envelope";
import Mascot from "../../components/mascot/Mascot";
import { MODE_LABEL, type MascotMode } from "../../components/mascot/types";
import { ProgressRing, useToast } from "../../components/ui";
import { api } from "../../lib/api";
import { playBase64, Recorder, type Playback } from "../../lib/audio";
import { DEMO_MODE, LANGUAGES } from "../../lib/config";
import { kcal } from "../../lib/format";
import type { ParsedItem, VoiceCard, VoiceTurn } from "../../lib/types";
import { ItemsEditor } from "../today/LogSheet";

function Card({ card, turnId, onClose }: { turnId: string; card: VoiceCard; onClose: () => void }) {
  const nav = useNavigate();
  const toast = useToast();
  const [items, setItems] = useJourney<(ParsedItem & { base: number })[]>(
    "voice.items." + turnId,
    card.type === "log_confirm" ? card.items.map((i) => ({ ...i, base: i.servings })) : [],
  );
  const [saved, setSaved] = useJourney("voice.saved." + turnId, false);
  const [saving, setSaving] = useState(false);
  if (card.type === "reco") return <EnvelopeView env={card.envelope} compact />;
  if (card.type === "intake") {
    const t = card.today;
    return (
      <div className="row" style={{ gap: 16 }}>
        <ProgressRing value={t.consumed.kcal} max={t.targets.kcal} size={96} stroke={10}>
          <b>{kcal(t.consumed.kcal)}</b>
        </ProgressRing>
        <div className="stack" style={{ gap: 4 }}>
          <b>
            {kcal(Math.max(0, t.remaining.kcal ?? 0))}
            {copy.kcalLeft}
          </b>
          <span className="muted">
            {copy.protein}
            {Math.round(t.consumed.protein_g)} / {t.targets.protein_g}
            {copy.g}
          </span>
          <button
            className="btn btn-soft"
            style={{ padding: "8px 12px" }}
            onClick={() => {
              onClose();
              nav("/today");
            }}
          >
            {copy.openToday}
          </button>
        </div>
      </div>
    );
  }
  if (card.type === "action")
    return (
      <button
        className="btn btn-primary btn-block"
        onClick={() => {
          onClose();
          nav("/scan");
        }}
      >
        {copy.openMenuScanner}
      </button>
    );
  const save = async () => {
    setSaving(true);
    try {
      const slot =
        card.slot ??
        (new Date().getHours() < 11
          ? "breakfast"
          : new Date().getHours() < 16
            ? "lunch"
            : new Date().getHours() < 19
              ? "snack"
              : "dinner");
      await api.logMeal({
        slot,
        source: "voice",
        items: items.map((i) => ({
          name: i.matched_name ?? i.name,
          food_id: i.food_id,
          servings: i.servings,
          quantity_g: i.quantity_g,
          nutrition: i.nutrition,
          provenance: i.provenance,
          confidence: i.confidence,
        })),
      });
      setSaved(true);
      toast(copy.logged);
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setSaving(false);
    }
  };
  return saved ? (
    <div style={{ textAlign: "center", fontWeight: 800 }}>{copy.loggedToToday}</div>
  ) : (
    <div className="stack" style={{ gap: 10 }}>
      <ItemsEditor items={items} onChange={setItems} />
      <button className="btn btn-primary btn-block" disabled={!items.length || saving} onClick={save}>
        {copy.confirm}
        {kcal(items.reduce((a, i) => a + i.nutrition.kcal, 0))}
        {copy.kcal}
      </button>
    </div>
  );
}

export default function VoiceOverlay({
  onClose,
  preferredLanguage,
}: {
  preferredLanguage?: string;
  onClose: () => void;
}) {
  const [mode, setMode] = useState<MascotMode>("idle");
  const [lang, setLang] = useJourney("voice.lang", preferredLanguage || "auto");
  const [turn, setTurn] = useJourney<(VoiceTurn & { turnId: string }) | null>("voiceTurn", null);
  const [typed, setTyped] = useJourney("voiceText", "");
  const level = useRef({ current: 0 });
  const rec = useRef<Recorder | null>(null);
  const play = useRef<Playback | null>(null);
  const toast = useToast();
  const [retryBlob, setRetryBlob] = useState<Blob | null>(null);
  const wave = useRef<SVGSVGElement>(null);
  useEffect(() => {
    if (mode !== "listening" && mode !== "speaking") return;
    let frame = 0;
    const tick = () => {
      wave.current?.querySelectorAll("rect").forEach((r, i) => {
        const height = 3 + (Math.min(32, level.current.current * 32) * (1 + Math.cos(i * 1.4))) / 2;
        r.setAttribute("height", String(height));
        r.setAttribute("y", String(18 - height / 2));
      });
      frame = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(frame);
  }, [mode]);

  useEffect(
    () => () => {
      rec.current?.cancel();
      play.current?.stop();
    },
    [],
  );
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);

  const speak = async (t: VoiceTurn) => {
    setTurn({ ...t, turnId: crypto.randomUUID(), audio_b64: null }, true);
    if (!t.audio_b64) {
      setMode(t.transcript.trim() ? "idle" : "gentle-concern");
      return;
    }
    setMode("speaking");
    try {
      play.current = await playBase64(t.audio_b64, t.audio_mime ?? "audio/mpeg", level.current);
      await play.current.done;
    } catch {
      /* audio blocked: still show text */
    }
    setMode((m) => (m === "speaking" ? "idle" : m));
  };

  const send = async (blob: Blob) => {
    setMode("thinking");
    try {
      setRetryBlob(blob);
      const response = await api.voiceTurn(blob, lang);
      if (!response.audio_b64) toast(copy.textReplyOnly);
      await speak(response);
      setRetryBlob(null);
    } catch (e) {
      toast((e as Error).message);
      setMode("gentle-concern");
    }
  };

  const stopRec = async () => {
    const r = rec.current;
    if (!r) return;
    rec.current = null;
    const blob = await r.stop();
    if (Date.now() - r.startedAt < 500) {
      toast(copy.thatRecordingWasTooShortTry);
      setMode("gentle-concern");
      return;
    }
    void send(blob);
  };

  const toggle = async () => {
    if (mode === "listening") return stopRec();
    play.current?.stop();
    if (DEMO_MODE) {
      // demo: show the listening state briefly, then a canned turn
      setMode("listening");
      const t0 = performance.now();
      const fake = () => {
        const e = performance.now() - t0;
        level.current.current = e < 2200 ? Math.abs(Math.sin(e / 120)) * 0.6 : 0;
        if (e < 2200) requestAnimationFrame(fake);
      };
      requestAnimationFrame(fake);
      setTimeout(() => {
        setMode("thinking");
        void api.voiceTurn(new Blob(), lang).then(speak);
      }, 2300);
      return;
    }
    try {
      const r = new Recorder(level.current, () => void stopRec());
      rec.current = r;
      await r.start();
      setMode("listening");
    } catch {
      rec.current?.cancel();
      toast(copy.microphonePermissionIsNeededForVoice);
      rec.current = null;
      setMode("idle");
    }
  };

  const sendTyped = async () => {
    if (!typed.trim() || mode === "thinking" || mode === "listening") return;
    setMode("thinking");
    const text = typed;
    try {
      await speak(await api.voiceText(text, lang));
      setTyped("");
    } catch (e) {
      toast((e as Error).message);
      setMode("idle");
    }
  };

  return (
    <motion.div
      className="voice"
      data-mode={mode}
      role="dialog"
      aria-label={copy.voiceAssistant}
      initial={{ opacity: 0, scale: 1.04 }}
      animate={{ opacity: 1, scale: 1 }}
      exit={{ opacity: 0, scale: 1.04 }}
      transition={{ duration: 0.35 }}
    >
      <div className="aurora" aria-hidden>
        <i />
        <i />
        <i />
        <i />
      </div>
      <div className="voice-top">
        <h2>{copy.voiceLounge}</h2>
        <label className="field">
          {copy.language}
          <select
            className="lang-select"
            value={lang}
            onChange={(e) => setLang(e.target.value)}
            aria-label={copy.language}
          >
            {LANGUAGES.map((l) => (
              <option key={l.code} value={l.code}>
                {l.native}
              </option>
            ))}
          </select>
        </label>
        <button className="icon-btn" onClick={onClose} aria-label={copy.close}>
          ✕
        </button>
      </div>

      <Mascot mode={mode} level={level.current} size={140} />
      <svg ref={wave} aria-hidden width="100" height="36">
        {Array.from({ length: 15 }, (_, i) => (
          <rect key={i} x={i * 7} y="16" width="3" height="4" rx="2" fill="var(--verified)" />
        ))}
      </svg>
      {retryBlob && (mode === "idle" || mode === "gentle-concern") && (
        <button className="text-link" onClick={() => send(retryBlob)}>
          {copy.retryRecording}
        </button>
      )}
      <span className="state-chip" aria-live="polite">
        <span className="led" />
        {MODE_LABEL[mode]}
      </span>

      <div className="stack" style={{ alignItems: "center", gap: 10, marginTop: 14, width: "100%" }}>
        <AnimatePresence mode="wait">
          {turn ? (
            <motion.div
              key="t"
              className="stack"
              style={{ alignItems: "center", gap: 10 }}
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
            >
              <button className="text-link" onClick={() => setTyped(turn.transcript)}>
                {copy.editTranscript}
              </button>
              <p lang={turn.language} className="transcript">
                “{turn.transcript}”
              </p>
              <p lang={turn.reply_language ?? turn.language} className="reply">
                {turn.reply_text}
              </p>
            </motion.div>
          ) : (
            <motion.p key="h" className="reply" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
              {copy.tryIFeelLikeRajmaTonight}
            </motion.p>
          )}
        </AnimatePresence>
        <AnimatePresence>
          {turn?.card && (
            <motion.div
              className="voice-card"
              initial={{ opacity: 0, y: 30, scale: 0.96 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0 }}
              transition={{ type: "spring", damping: 22, stiffness: 220, delay: 0.15 }}
            >
              <Card turnId={turn.turnId} key={turn.turnId} card={turn.card} onClose={onClose} />
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      <div style={{ flex: 1, minHeight: 16 }} />
      <motion.button
        className={`talk-btn ${mode === "listening" ? "rec" : ""}`}
        whileTap={{ scale: 0.92 }}
        onClick={toggle}
        disabled={mode === "thinking"}
        aria-label={mode === "listening" ? copy.stop : copy.talk}
      >
        {mode === "listening" ? <Square /> : <Mic />}
      </motion.button>
      <div className="voice-type" style={{ marginTop: 14 }}>
        <input
          aria-label={copy.typeAMessage}
          className="input"
          placeholder={copy.orTypeIt}
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && sendTyped()}
        />
        <button
          className="btn btn-soft"
          onClick={sendTyped}
          disabled={!typed.trim() || mode === "thinking" || mode === "listening"}
        >
          {copy.send}
        </button>
      </div>
    </motion.div>
  );
}

const copy = english.VoiceOverlay;
