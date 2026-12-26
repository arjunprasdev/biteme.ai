import { motion } from "framer-motion";
export default function Ring({ value, max, size = 120, stroke = 12, label, sub }: { value: number; max: number; size?: number; stroke?: number; label: string; sub?: string }) {
  const r = (size - stroke) / 2, c = 2 * Math.PI * r, pct = max > 0 ? Math.min(value / max, 1) : 0;
  return (
    <div className="ring" style={{ width: size, height: size }}>
      <svg width={size} height={size}>
        <defs><linearGradient id="rg" x1="0" x2="1"><stop offset="0" stopColor="#F4A26B" /><stop offset="1" stopColor="#B5402C" /></linearGradient></defs>
        <circle cx={size / 2} cy={size / 2} r={r} stroke="rgba(181,64,44,.12)" strokeWidth={stroke} fill="none" />
        <motion.circle cx={size / 2} cy={size / 2} r={r} stroke="url(#rg)" strokeWidth={stroke} fill="none" strokeLinecap="round"
          strokeDasharray={c} initial={{ strokeDashoffset: c }} animate={{ strokeDashoffset: c * (1 - pct) }} transition={{ duration: 1.2, ease: [0.2, 0.8, 0.2, 1] }} />
      </svg>
      <div className="ring__label"><b>{label}</b>{sub && <span className="tiny muted">{sub}</span>}</div>
    </div>
  );
}
