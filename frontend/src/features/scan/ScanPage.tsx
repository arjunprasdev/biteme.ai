import { useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import EnvelopeView from "../../components/Envelope";
import { useToast } from "../../components/ui";
import { api } from "../../lib/api";
import { prepareImage } from "../../lib/image";
import type { Envelope, ScanStatus } from "../../lib/types";

const STEPS: { key: ScanStatus["status"]; label: string; icon: string }[] = [
  { key: "reading", label: "Reading the menu (Sarvam Vision)", icon: "📖" },
  { key: "matching", label: "Matching dishes to nutrition data", icon: "🔎" },
  { key: "ranking", label: "Ranking for your goal & today", icon: "⚖️" },
];
const MAX = 5;
const POLL_MS = 1100;
const POLL_LIMIT_MS = 3 * 60_000;

export default function ScanPage() {
  const [files, setFiles] = useState<{ blob: Blob; url: string }[]>([]);
  const [restaurant, setRestaurant] = useState("");
  const [pasted, setPasted] = useState("");
  const [showPaste, setShowPaste] = useState(false);
  const [status, setStatus] = useState<ScanStatus["status"] | null>(null);
  const [env, setEnv] = useState<Envelope | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const toast = useToast();
  const qc = useQueryClient();
  const poll = useRef<number>(0);
  // Bumped on reset/unmount so an in-flight poll (or createScan) from an abandoned scan stops updating the page.
  const gen = useRef(0);
  useEffect(() => () => { gen.current++; window.clearTimeout(poll.current); }, []);

  const add = async (list: FileList | null) => {
    if (!list) return;
    const room = MAX - files.length;
    const picked = Array.from(list).slice(0, room);
    if (list.length > room) toast(`Up to ${MAX} photos per scan`);
    const prepared = await Promise.all(picked.map(async (f) => { const b = await prepareImage(f); return { blob: b, url: URL.createObjectURL(b) }; }));
    setFiles((x) => [...x, ...prepared]);
  };

  const start = async () => {
    const my = ++gen.current;
    const live = () => gen.current === my;
    setEnv(null);
    setStatus("queued");
    const fail = (msg: string) => { if (!live()) return; toast(msg); setStatus(null); };
    try {
      const { scan_id } = await api.createScan(files.map((f) => f.blob), { menuText: pasted || undefined, restaurantName: restaurant || undefined });
      if (!live()) return;
      const started = Date.now();
      let misses = 0;
      const tick = async () => {
        let s: ScanStatus;
        try { s = await api.getScan(scan_id); misses = 0; } catch (e) {
          if (!live()) return;
          // Ride out brief network blips (mobile), give up after a few consecutive failures.
          if (++misses >= 4) return fail((e as Error).message);
          poll.current = window.setTimeout(tick, POLL_MS * 2);
          return;
        }
        if (!live()) return;
        setStatus(s.status);
        if (s.status === "done") {
          if (!s.envelope) return fail("Couldn't build recommendations for this menu. Try another photo.");
          setEnv(s.envelope);
          qc.invalidateQueries({ queryKey: ["today"] });
          return;
        }
        if (s.status === "failed") return fail(s.error ?? "Scan failed");
        if (Date.now() - started > POLL_LIMIT_MS) return fail("This is taking too long. Please try again.");
        poll.current = window.setTimeout(tick, POLL_MS);
      };
      void tick();
    } catch (e) { fail((e as Error).message); }
  };

  const remove = (i: number) => setFiles((x) => { URL.revokeObjectURL(x[i].url); return x.filter((_, j) => j !== i); });
  const reset = () => { gen.current++; window.clearTimeout(poll.current); files.forEach((f) => URL.revokeObjectURL(f.url)); setFiles([]); setEnv(null); setStatus(null); setPasted(""); setRestaurant(""); };
  const busy = status && status !== "done";
  const stepIdx = STEPS.findIndex((s) => s.key === status);

  return (
    <div className="stack" style={{ gap: 18 }}>
      <div className="row between">
        <div><h1 className="page-title">Scan a menu</h1><p className="sub">Up to {MAX} photos — we'll read every page.</p></div>
        {(env || files.length > 0) && <button className="btn btn-ghost" onClick={reset}>Reset</button>}
      </div>

      <AnimatePresence mode="wait">
        {env ? (
          <motion.div key="res" initial={{ opacity: 0 }} animate={{ opacity: 1 }}><EnvelopeView env={env} /></motion.div>
        ) : busy ? (
          <motion.div key="busy" className="card stack" initial={{ opacity: 0, scale: 0.98 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0 }}>
            <div className="steps">
              {STEPS.map((s, i) => (
                <div key={s.key} className={`step ${i === stepIdx ? "on" : ""} ${i < stepIdx ? "done" : ""}`}>
                  <span className="b">{i < stepIdx ? "✓" : s.icon}</span>{s.label}
                  {i === stepIdx && <motion.span animate={{ opacity: [0.2, 1, 0.2] }} transition={{ repeat: Infinity, duration: 1.2 }}>…</motion.span>}
                </div>
              ))}
            </div>
            {[0, 1, 2].map((i) => <div key={i} className="shimmer" style={{ height: 74 }} />)}
          </motion.div>
        ) : (
          <motion.div key="form" className="stack" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
            <button className="drop" onClick={() => input.current?.click()} disabled={files.length >= MAX}>
              <span style={{ fontSize: 40 }}>📷</span>
              <b>Take or choose menu photos</b>
              <span className="muted">{files.length}/{MAX} added · JPG/PNG</span>
            </button>
            <input ref={input} type="file" accept="image/*" capture="environment" multiple hidden onChange={(e) => { void add(e.target.files); e.target.value = ""; }} />
            {files.length > 0 && (
              <div className="thumbs">
                <AnimatePresence>
                  {files.map((f, i) => (
                    <motion.div key={f.url} className="thumb" initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0.6, opacity: 0 }}>
                      <img src={f.url} alt={`Menu page ${i + 1}`} />
                      <button aria-label="Remove" onClick={() => remove(i)}>✕</button>
                    </motion.div>
                  ))}
                </AnimatePresence>
              </div>
            )}
            <div className="field"><label htmlFor="rn">Restaurant (optional)</label>
              <input id="rn" className="input" placeholder="e.g. Meghana Foods" value={restaurant} onChange={(e) => setRestaurant(e.target.value)} /></div>
            <button className="btn btn-ghost" onClick={() => setShowPaste((s) => !s)}>{showPaste ? "Hide" : "No camera? Paste menu text"}</button>
            {showPaste && <textarea className="input" placeholder={"Paneer Tikka 280\nDal Makhani 240\n…"} value={pasted} onChange={(e) => setPasted(e.target.value)} />}
            <button className="btn btn-primary btn-block" disabled={!files.length && !pasted.trim()} onClick={start}>✨ Find my best picks</button>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
