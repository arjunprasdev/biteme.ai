import { AnimatePresence, motion } from "framer-motion";
import { useCallback, useEffect, useRef, useState } from "react";
import Morph from "../../components/morph/Morph";
import type { MorphMode } from "../../components/morph/LivingMorph";
import EnvelopeRenderer from "../../cards/EnvelopeRenderer";
import MenuCapture from "../scan/MenuCapture";
import { api } from "../../lib/api";
import { playB64, Recorder, unlockAudio } from "../../lib/audio";
import { haptic, LANGS } from "../../lib/format";
import type { Card, Envelope } from "../../lib/types";
import { IClose, IMic } from "../../components/ui/icons";
import { useAuth } from "../../lib/auth";
import type { VoiceOpenOpts } from "./VoiceContext";

type Phase = "idle" | "listening" | "thinking" | "speaking" | "capture";
const STATE_TEXT: Record<Phase, string> = {
  idle: "Hold to talk · tap to toggle", listening: "Listening…", thinking: "Thinking…", speaking: "Speaking", capture: "Show me the menu",
};
const MODE: Record<Phase, MorphMode> = { idle: "idle", listening: "listening", thinking: "thinking", speaking: "speaking", capture: "happy" };

export default function VoiceOverlay({ opts, onClose }: { opts: VoiceOpenOpts; onClose: () => void }) {
  const { me } = useAuth();
  const [phase, setPhase] = useState<Phase>(opts.startCapture ? "capture" : "idle");
  const [caption, setCaption] = useState("Hi! Ask me what to order, or say “scan the menu”.");
  const [you, setYou] = useState<string | null>(null);
  const [cards, setCards] = useState<Card[]>([]);
  const [lang, setLang] = useState(me?.profile.language_code || "en-IN");
  const [error, setError] = useState<string | null>(null);
  const level = useRef(0);
  const vsid = useRef<string | undefined>(undefined);
  const rec = useRef<Recorder | null>(null);
  const player = useRef<{ stop: () => void } | null>(null);
  const pressAt = useRef(0);
  const toggleMode = useRef(false);

  const apply = useCallback(async (env: Envelope) => {
    if (env.session?.voice_session_id) vsid.current = String(env.session.voice_session_id);
    if (env.transcript) setYou(env.transcript);
    if (env.language_code) setLang(env.language_code);
    if (env.cards?.length) setCards(env.cards);
    if (env.speech_text) setCaption(env.speech_text);
    if (env.actions?.some((a) => a.type === "open_camera")) {
      setPhase("capture");
      if (env.audio_b64) { player.current = playB64(env.audio_b64, (v) => (level.current = v)); }
      return;
    }
    if (env.audio_b64) {
      setPhase("speaking");
      const p = playB64(env.audio_b64, (v) => (level.current = v)); player.current = p;
      await p.done.catch(() => {});
    }
    setPhase("idle");
  }, []);

  // Opened from a recommendation: attach it to a voice session and speak the top pick.
  useEffect(() => {
    if (!opts.recommendationSessionId) return;
    setPhase("thinking");
    api.recommendation(opts.recommendationSessionId, { voice: true, speak: true }).then(apply)
      .catch((e) => { setError(e.message); setPhase("idle"); });
  }, [opts.recommendationSessionId, apply]);

  useEffect(() => () => { player.current?.stop(); rec.current?.stop(); }, []);

  async function startRec() {
    setError(null); unlockAudio(); player.current?.stop();
    if (!Recorder.supported()) { setError("Voice isn't supported in this browser."); return; }
    try {
      rec.current = new Recorder((v) => (level.current = v));
      await rec.current.start(() => stopRec());
      setPhase("listening"); haptic(15);
    } catch { setError("Microphone permission is needed to talk to BiteMe."); setPhase("idle"); }
  }

  async function stopRec() {
    const r = rec.current; rec.current = null; toggleMode.current = false;
    if (!r) return;
    const blob = await r.stop();
    haptic(10);
    if (blob.size < 2000) { setPhase("idle"); setCaption("That was quick — hold the button while you speak."); return; }
    setPhase("thinking"); setCards([]);
    try { await apply(await api.voiceTurn(blob, vsid.current)); }
    catch (e) { setError((e as Error).message); setPhase("idle"); }
  }

  function onDown() {
    if (phase === "thinking") return;
    if (rec.current && toggleMode.current) { stopRec(); return; }
    pressAt.current = Date.now(); startRec();
  }
  function onUp() {
    if (!rec.current) return;
    if (Date.now() - pressAt.current < 350) { toggleMode.current = true; return; } // tap = toggle mode
    if (!toggleMode.current) stopRec();
  }

  async function onScanDone(sid: string) {
    setPhase("thinking"); setCaption("Got it! Picking the best dishes for you…");
    try { await apply(await api.recommendation(sid, { voice: true, speak: true, voice_session_id: vsid.current })); }
    catch (e) { setError((e as Error).message); setPhase("idle"); }
  }

  const native = LANGS.find((l) => l.code === lang)?.native || "English";

  return (
    <motion.div className="voice" role="dialog" aria-label="Talk to BiteMe" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
      <div className="voice__aurora" aria-hidden><i /><i /><i /><i /></div>
      <div className="voice__top">
        <span className="voice__lang">🗣️ {native}</span>
        <button className="voice__close" aria-label="Close" onClick={onClose}><IClose width={20} /></button>
      </div>

      <div className={`voice__stage ${cards.length || phase === "capture" ? "voice__stage--compact" : ""}`}>
        <motion.div layout transition={{ type: "spring", stiffness: 140, damping: 20 }}>
          <Morph palette="aurora" mode={MODE[phase]} level={level} size={phase === "capture" || cards.length ? "min(36vw, 150px)" : "min(68vw, 320px)"} onTap={() => phase === "idle" && startRec().then(() => (toggleMode.current = true))} />
        </motion.div>
        <span className="voice__state">{phase === "thinking" ? <span className="typing"><i /><i /><i /></span> : STATE_TEXT[phase]}</span>
        <AnimatePresence mode="wait">
          <motion.p key={caption} className={`voice__caption ${cards.length || phase === "capture" ? "voice__caption--clamp" : ""}`} aria-live="polite" initial={{ opacity: 0, y: 8, filter: "blur(4px)" }}
            animate={{ opacity: 1, y: 0, filter: "blur(0px)" }} exit={{ opacity: 0, y: -8 }}>{caption}</motion.p>
        </AnimatePresence>
        {you && <p className="voice__you">You: “{you}”</p>}
        {error && <p className="notice notice--err">{error}</p>}
      </div>

      <div className="voice__dock">
        <div className="voice__cards">
          {phase === "capture" ? (
            <motion.div className="card" initial={{ y: 40, opacity: 0 }} animate={{ y: 0, opacity: 1 }}>
              <MenuCapture channel="voice" voiceSessionId={vsid.current} onComplete={onScanDone} compact />
            </motion.div>
          ) : (
            <EnvelopeRenderer cards={cards} mode="compact" onOption={(o) => (o.startsWith("Scan") ? setPhase("capture") : setCaption("Hold the mic and ask me."))} />
          )}
        </div>
        {phase !== "capture" && (
          <>
            <motion.button className={`ptt ${phase === "listening" ? "ptt--rec" : ""}`} aria-label={phase === "listening" ? "Stop" : "Talk"}
              onPointerDown={onDown} onPointerUp={onUp} onContextMenu={(e) => e.preventDefault()}
              animate={{ scale: phase === "listening" ? [1, 1.08, 1] : 1 }} transition={{ repeat: phase === "listening" ? Infinity : 0, duration: 1.2 }}>
              <IMic />
            </motion.button>
            <span className="ptt__hint">{phase === "listening" ? "Release (or tap) when you're done" : "Speak in any Indian language"}</span>
          </>
        )}
        {phase === "capture" && <button className="btn btn--ghost" onClick={() => setPhase("idle")}>Back to talking</button>}
      </div>
    </motion.div>
  );
}
