import { AnimatePresence, motion } from "framer-motion";
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { BODY_PATH } from "./mascot/MascotSVG";

export function LogoMark({ size = 30 }: { size?: number }) {
  return (
    <svg viewBox="0 0 200 200" width={size} height={size} aria-hidden>
      <path d="M18 128 A86 26 -10 0 1 184 98" fill="none" stroke="#F2A46F" strokeWidth="12" strokeLinecap="round" />
      <path d={BODY_PATH} fill="#C65A3E" />
      <path d="M66 86 q12 -14 24 0 M110 86 q12 -14 24 0" stroke="#fff" strokeWidth="9" fill="none" strokeLinecap="round" />
      <path d="M84 104 h32 a16 17 0 0 1 -32 0 z" fill="#fff" />
      <path d="M184 98 A86 26 -10 0 1 18 128" fill="none" stroke="#F2A46F" strokeWidth="12" strokeLinecap="round" />
    </svg>
  );
}

export function Brand() {
  return <div className="brand"><LogoMark /> <span>Bite<b>Me</b>.ai</span></div>;
}

export function Sheet({ open, onClose, children, label }: { open: boolean; onClose: () => void; children: ReactNode; label: string }) {
  return createPortal(
    <AnimatePresence>
      {open && (
        <>
          <motion.div className="scrim" onClick={onClose} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} />
          <motion.div className="sheet" role="dialog" aria-label={label} aria-modal
            initial={{ y: "100%" }} animate={{ y: 0 }} exit={{ y: "100%" }} transition={{ type: "spring", damping: 30, stiffness: 320 }}
            drag="y" dragConstraints={{ top: 0, bottom: 0 }} dragElastic={{ top: 0, bottom: 0.6 }}
            onDragEnd={(_, i) => { if (i.offset.y > 120 || i.velocity.y > 600) onClose(); }}>
            <div className="grab" />
            {children}
          </motion.div>
        </>
      )}
    </AnimatePresence>,
    document.body,
  );
}

export function Stepper({ value, onChange, step = 0.5, min = 0.5, max = 6 }: { value: number; onChange: (v: number) => void; step?: number; min?: number; max?: number }) {
  return (
    <span className="stepper">
      <button type="button" aria-label="less" onClick={() => onChange(Math.max(min, +(value - step).toFixed(2)))}>−</button>
      <span>{value}×</span>
      <button type="button" aria-label="more" onClick={() => onChange(Math.min(max, +(value + step).toFixed(2)))}>+</button>
    </span>
  );
}

export function ProgressRing({ value, max, size = 190, stroke = 16, children }: { value: number; max: number; size?: number; stroke?: number; children?: ReactNode }) {
  const r = (size - stroke) / 2, c = 2 * Math.PI * r;
  const pct = Math.min(1, max ? value / max : 0);
  const over = value > max;
  return (
    <div className="ring-wrap" style={{ width: size, height: size }}>
      <svg width={size} height={size} style={{ transform: "rotate(-90deg)" }}>
        <defs>
          <linearGradient id="rg" x1="0" x2="1"><stop offset="0" stopColor="#F2A46F" /><stop offset="1" stopColor="#C65A3E" /></linearGradient>
        </defs>
        <circle cx={size / 2} cy={size / 2} r={r} stroke="var(--sand)" strokeWidth={stroke} fill="none" />
        <motion.circle cx={size / 2} cy={size / 2} r={r} stroke={over ? "#b8674c" : "url(#rg)"} strokeWidth={stroke} fill="none"
          strokeLinecap="round" strokeDasharray={c} initial={{ strokeDashoffset: c }} animate={{ strokeDashoffset: c * (1 - pct) }}
          transition={{ duration: 1.1, ease: [0.2, 0.8, 0.2, 1] }} />
      </svg>
      <div className="ring-center">{children}</div>
    </div>
  );
}

export function MacroBar({ label, value, target, color, unit = "g" }: { label: string; value: number; target: number; color: string; unit?: string }) {
  const pct = Math.min(100, target ? (value / target) * 100 : 0);
  return (
    <div className="macro">
      <div className="lbl"><span>{label}</span><span>{Math.round(value)}<span className="muted"> / {Math.round(target)} {unit}</span></span></div>
      <div className="bar"><motion.span style={{ background: color }} initial={{ width: 0 }} animate={{ width: `${pct}%` }} transition={{ duration: 0.9, ease: "easeOut" }} /></div>
    </div>
  );
}

/* ---------- toasts ---------- */
const ToastCtx = createContext<(msg: string) => void>(() => {});
export function ToastProvider({ children }: { children: ReactNode }) {
  const [msg, setMsg] = useState<{ id: number; text: string } | null>(null);
  const show = useCallback((text: string) => {
    const id = Date.now();
    setMsg({ id, text });
    setTimeout(() => setMsg((m) => (m?.id === id ? null : m)), 2800);
  }, []);
  return (
    <ToastCtx.Provider value={show}>
      {children}
      <AnimatePresence>
        {msg && <motion.div key={msg.id} className="toast" role="status" initial={{ y: -30, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: -30, opacity: 0 }}>{msg.text}</motion.div>}
      </AnimatePresence>
    </ToastCtx.Provider>
  );
}
export const useToast = () => useContext(ToastCtx);

const EASE: [number, number, number, number] = [0.2, 0.8, 0.2, 1];
export const fadeUp = { initial: { opacity: 0, y: 14 }, animate: { opacity: 1, y: 0 }, transition: { duration: 0.45, ease: EASE } };
export const stagger = (i: number) => ({ ...fadeUp, transition: { ...fadeUp.transition, delay: 0.06 * i } });
