import { english } from "../i18n/en";
import { AnimatePresence, motion } from "framer-motion";
import { createContext, useCallback, useEffect, useRef, useContext, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
export function LogoMark({ size = 30 }: { size?: number }) {
  return <img src="/brand/mark.svg" width={size} height={size} alt="" />;
}

export function Brand() {
  return (
    <div className="brand">
      <LogoMark />{" "}
      <span>
        {copy.bite}
        <b>{copy.me}</b>
        {copy.ai}
      </span>
    </div>
  );
}

export function Sheet({
  open,
  onClose,
  children,
  label,
}: {
  open: boolean;
  onClose: () => void;
  children: ReactNode;
  label: string;
}) {
  const dialog = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    if (!open) return;
    const origin = document.activeElement as HTMLElement | null;
    dialog.current?.focus();
    function onKey(event: KeyboardEvent) {
      const stack = document.querySelectorAll('[aria-modal="true"]');
      if (stack[stack.length - 1] !== dialog.current) return;
      if (event.key === "Escape") {
        event.stopImmediatePropagation();
        close.current();
        return;
      }
      if (event.key !== "Tab") return;
      const focusable = dialog.current?.querySelectorAll<HTMLElement>(
        "button:not(:disabled),input:not(:disabled),select,textarea,summary,a[href]",
      );
      if (!focusable?.length) return;
      const first = focusable[0],
        last = focusable[focusable.length - 1];
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      origin?.focus();
    };
  }, [open]);
  return createPortal(
    <AnimatePresence>
      {open && (
        <>
          <motion.div
            className="scrim"
            onClick={onClose}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
          />
          <motion.div
            ref={dialog}
            tabIndex={-1}
            className="sheet"
            role="dialog"
            aria-label={label}
            aria-modal
            initial={{ y: "100%" }}
            animate={{ y: 0 }}
            exit={{ y: "100%" }}
            transition={{ type: "spring", damping: 30, stiffness: 320 }}
            drag="y"
            dragConstraints={{ top: 0, bottom: 0 }}
            dragElastic={{ top: 0, bottom: 0.6 }}
            onDragEnd={(_, i) => {
              if (i.offset.y > 120 || i.velocity.y > 600) onClose();
            }}
          >
            <div className="grab" />
            {children}
          </motion.div>
        </>
      )}
    </AnimatePresence>,
    document.body,
  );
}

export function Stepper({
  value,
  onChange,
  step = 0.5,
  min = 0.01,
  max = 999.99,
}: {
  value: number;
  onChange: (v: number) => void;
  step?: number;
  min?: number;
  max?: number;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <span className="stepper">
      <button
        type="button"
        aria-label={copy.less}
        onClick={() => onChange(Math.max(min, +(value - step).toFixed(2)))}
      >
        −
      </button>
      <input
        aria-label="Number of servings"
        type="number"
        inputMode="decimal"
        step="0.01"
        min={min}
        max={Math.max(value, max)}
        value={draft ?? value}
        onChange={(e) => {
          const raw = e.currentTarget.value;
          setDraft(raw);
          const n = e.currentTarget.valueAsNumber;
          if (Number.isFinite(n) && e.currentTarget.validity.valid) onChange(n);
        }}
        onBlur={() => setDraft(null)}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            e.currentTarget.blur();
          }
        }}
      />
      <span aria-hidden>×</span>
      <button
        type="button"
        aria-label={copy.more}
        onClick={() => onChange(Math.min(max, +(value + step).toFixed(2)))}
      >
        +
      </button>
    </span>
  );
}

export function ProgressRing({
  value,
  max,
  size = 190,
  stroke = 16,
  children,
}: {
  value: number;
  max: number;
  size?: number;
  stroke?: number;
  children?: ReactNode;
}) {
  const r = (size - stroke) / 2,
    c = 2 * Math.PI * r;
  const pct = Math.min(1, max ? value / max : 0);
  const over = value > max;
  return (
    <div className="ring-wrap" style={{ width: size, height: size }}>
      <svg width={size} height={size} style={{ transform: "rotate(-90deg)" }}>
        <defs>
          <linearGradient id="rg" x1="0" x2="1">
            <stop offset="0" stopColor="var(--sage)" />
            <stop offset="1" stopColor="var(--forest)" />
          </linearGradient>
        </defs>
        <circle cx={size / 2} cy={size / 2} r={r} stroke="var(--sand)" strokeWidth={stroke} fill="none" />
        <motion.circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          stroke={over ? "var(--apricot-deep)" : "url(#rg)"}
          strokeWidth={stroke}
          fill="none"
          strokeLinecap="round"
          strokeDasharray={c}
          initial={{ strokeDashoffset: c }}
          animate={{ strokeDashoffset: c * (1 - pct) }}
          transition={{ duration: 1.1, ease: [0.2, 0.8, 0.2, 1] }}
        />
      </svg>
      <div className="ring-center">{children}</div>
    </div>
  );
}

export function MacroBar({
  label,
  value,
  target,
  color,
  unit = "g",
}: {
  label: string;
  value: number;
  target: number;
  color: string;
  unit?: string;
}) {
  const pct = Math.min(100, target ? (value / target) * 100 : 0);
  return (
    <div className="macro">
      <div className="lbl">
        <span>{label}</span>
        <span>
          {Math.round(value)}
          <span className="muted">
            {" "}
            / {Math.round(target)} {unit}
          </span>
        </span>
      </div>
      <div className="bar">
        <motion.span
          style={{ background: color }}
          initial={{ width: 0 }}
          animate={{ width: `${pct}%` }}
          transition={{ duration: 0.9, ease: "easeOut" }}
        />
      </div>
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
        {msg && (
          <motion.div
            key={msg.id}
            className="toast"
            role="status"
            initial={{ y: -30, opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            exit={{ y: -30, opacity: 0 }}
          >
            {msg.text}
          </motion.div>
        )}
      </AnimatePresence>
    </ToastCtx.Provider>
  );
}
export const useToast = () => useContext(ToastCtx);

const EASE: [number, number, number, number] = [0.2, 0.8, 0.2, 1];
export const fadeUp = {
  initial: { opacity: 0, y: 14 },
  animate: { opacity: 1, y: 0 },
  transition: { duration: 0.24, ease: EASE },
};
export const stagger = (i: number) => ({
  ...fadeUp,
  transition: { ...fadeUp.transition, delay: 0.02 * Math.min(i, 3) },
});

const copy = english.ui;
