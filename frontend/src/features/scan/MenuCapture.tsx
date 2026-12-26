import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../../lib/api";
import { supabase } from "../../lib/supabase";
import { prepareImage } from "../../lib/image";
import { haptic, LANGS } from "../../lib/format";
import type { ScanStatus } from "../../lib/types";
import { ICamera, ICheck, IPlus } from "../../components/ui/icons";
import { useAuth } from "../../lib/auth";

interface Shot { id: string; url: string; blob: Blob; sha256: string }
const STEPS = [
  { s: ["queued", "ocr_running"], label: "Reading the menu" },
  { s: ["structuring"], label: "Understanding each dish" },
  { s: ["matching"], label: "Matching Indian nutrition data" },
  { s: ["ranking"], label: "Personalising for your goal" },
];
const MAX = 6;

export default function MenuCapture({ channel = "ui", voiceSessionId, onComplete, compact = false }:
  { channel?: "ui" | "voice"; voiceSessionId?: string; onComplete: (sessionId: string) => void; compact?: boolean }) {
  const { me } = useAuth();
  const [shots, setShots] = useState<Shot[]>([]);
  const [lang, setLang] = useState(me?.profile.language_code || "en-IN");
  const [restaurant, setRestaurant] = useState("");
  const [phase, setPhase] = useState<"pick" | "uploading" | "processing" | "error">("pick");
  const [status, setStatus] = useState<ScanStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const cam = useRef<HTMLInputElement>(null), gal = useRef<HTMLInputElement>(null);
  const cleanup = useRef<() => void>(() => {});
  useEffect(() => () => cleanup.current(), []);

  async function addFiles(list: FileList | null) {
    if (!list) return;
    const files = Array.from(list).slice(0, MAX - shots.length);
    const prepared = await Promise.all(files.map(async (f) => ({ id: crypto.randomUUID(), ...(await prepareImage(f)) })));
    setShots((s) => [...s, ...prepared]); haptic();
  }

  async function start() {
    setErr(null); setPhase("uploading"); haptic(20);
    try {
      const scan = await api.createScan({ channel, image_count: shots.length, language_hint: lang, restaurant_name: restaurant || undefined, voice_session_id: voiceSessionId });
      await Promise.all(shots.map((s, i) => supabase.storage.from(scan.bucket).upload(scan.upload_paths[i], s.blob, { contentType: "image/jpeg", upsert: true })
        .then((r) => { if (r.error) throw new Error(`Upload failed: ${r.error.message}`); })));
      await api.startScan(scan.scan_id, shots.map((s, i) => ({ path: scan.upload_paths[i], sha256: s.sha256 })));
      setPhase("processing"); setStatus({ status: "queued", progress: 5 });
      watch(scan.scan_id);
    } catch (e) {
      setErr(e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong"); setPhase("error");
    }
  }

  function watch(id: string) {
    let done = false;
    const handle = (s: ScanStatus) => {
      if (done) return;
      setStatus(s);
      if ((s.status === "completed" || s.status === "partially_completed") && s.recommendation_session_id) {
        done = true; haptic(30); cleanup.current(); window.setTimeout(() => onComplete(s.recommendation_session_id!), 450);
      } else if (s.status === "failed") { done = true; cleanup.current(); setErr(s.error || "Scan failed"); setPhase("error"); }
    };
    const ch = supabase.channel(`scan-${id}`)
      .on("postgres_changes", { event: "UPDATE", schema: "public", table: "menu_scans", filter: `id=eq.${id}` },
        (p) => handle(p.new as unknown as ScanStatus))
      .subscribe();
    const poll = window.setInterval(() => api.scanStatus(id).then(handle).catch(() => {}), 2500); // Realtime fallback
    cleanup.current = () => { window.clearInterval(poll); supabase.removeChannel(ch); };
  }

  const stepIdx = status ? STEPS.findIndex((s) => s.s.includes(status.status)) : -1;

  return (
    <div className="stack" style={{ gap: 16 }}>
      <input ref={cam} type="file" accept="image/*" capture="environment" hidden onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
      <input ref={gal} type="file" accept="image/*" multiple hidden onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
      <AnimatePresence mode="wait">
        {phase === "pick" || phase === "error" ? (
          <motion.div key="pick" className="stack" style={{ gap: 14 }} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, y: -10 }}>
            {shots.length === 0 ? (
              <div className="drop">
                <img src="/brand/biteme-mark.png" alt="" width={64} />
                <h3>Show me the menu</h3>
                <p className="muted small">Snap each page. Any language works — Tamil, Hindi, Kannada, English and more.</p>
                <div className="row" style={{ marginTop: 6 }}>
                  <button className="btn btn--primary" onClick={() => cam.current?.click()}><ICamera width={20} />Camera</button>
                  <button className="btn btn--soft" onClick={() => gal.current?.click()}>Gallery</button>
                </div>
              </div>
            ) : (
              <div className="thumbs">
                <AnimatePresence>
                  {shots.map((s, i) => (
                    <motion.div layout key={s.id} className="thumb" initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0.6, opacity: 0 }}>
                      <img src={s.url} alt={`Menu page ${i + 1}`} />
                      <span className="pg">Page {i + 1}</span>
                      <button aria-label="Remove page" onClick={() => setShots((x) => x.filter((y) => y.id !== s.id))}>×</button>
                    </motion.div>
                  ))}
                  {shots.length < MAX && (
                    <motion.button layout key="add" className="thumb thumb--add" onClick={() => cam.current?.click()} aria-label="Add page">
                      <span className="stack center" style={{ gap: 4 }}><IPlus width={26} /><span className="tiny">Add page</span></span>
                    </motion.button>
                  )}
                </AnimatePresence>
              </div>
            )}
            {!compact && shots.length > 0 && (
              <div className="row" style={{ gap: 10 }}>
                <div className="field" style={{ flex: 1 }}>
                  <label htmlFor="ml">Menu language</label>
                  <select id="ml" className="input" value={lang} onChange={(e) => setLang(e.target.value)}>
                    {LANGS.map((l) => <option key={l.code} value={l.code}>{l.label} · {l.native}</option>)}
                  </select>
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label htmlFor="rn">Restaurant (optional)</label>
                  <input id="rn" className="input" value={restaurant} onChange={(e) => setRestaurant(e.target.value)} placeholder="e.g. Saravana Bhavan" />
                </div>
              </div>
            )}
            {err && <p className="notice notice--err">{err}</p>}
            {shots.length > 0 && (
              <button className="btn btn--primary btn--block" onClick={start}>
                <ICheck width={20} /> Done — find my best picks ({shots.length} page{shots.length > 1 ? "s" : ""})
              </button>
            )}
          </motion.div>
        ) : (
          <motion.div key="proc" className="stack" style={{ gap: 18 }} initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }}>
            {shots[0] && (
              <div className="scanline" style={{ height: compact ? 120 : 200 }}>
                <img src={shots[0].url} alt="" style={{ width: "100%", height: "100%", objectFit: "cover", filter: "saturate(.8)" }} />
              </div>
            )}
            <div className="bar"><i style={{ width: `${phase === "uploading" ? 4 : status?.progress ?? 5}%` }} /></div>
            <div className="steps">
              <div className={`step ${phase === "uploading" ? "on" : "done"}`}><span className="dot">{phase === "uploading" ? "↑" : "✓"}</span>Uploading {shots.length} page{shots.length > 1 ? "s" : ""}</div>
              {STEPS.map((s, i) => (
                <div key={s.label} className={`step ${phase === "uploading" ? "" : i < stepIdx ? "done" : i === stepIdx ? "on" : ""}`}>
                  <span className="dot">{i < stepIdx ? "✓" : i + 1}</span>{s.label}
                </div>
              ))}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
