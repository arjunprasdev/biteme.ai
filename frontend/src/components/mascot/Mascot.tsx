import { AnimatePresence, motion } from "framer-motion";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import MascotSVG from "./MascotSVG";
import type { LevelRef, MascotMode } from "./types";

const MascotGL = lazy(() => import("./MascotGL"));

function canWebGL(): boolean {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch { return false; }
}
const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/** Ripples make the direction of sound visible: they converge on the mascot while it listens
 *  and radiate out of it while it speaks. Spawn rate follows the live audio level. */
function Ripples({ mode, level }: { mode: MascotMode; level: LevelRef }) {
  const [rings, setRings] = useState<{ id: number; dir: "in" | "out" }[]>([]);
  const n = useRef(0);
  useEffect(() => {
    if (mode !== "listening" && mode !== "speaking") return;
    let last = 0, raf = 0;
    const tick = (t: number) => {
      const lv = level.current;
      const gap = mode === "listening" ? 900 - lv * 600 : 1100 - lv * 800;
      if (t - last > gap && (mode === "listening" || lv > 0.12)) {
        last = t;
        const id = ++n.current;
        setRings((r) => [...r.slice(-5), { id, dir: mode === "listening" ? "in" : "out" }]);
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [mode, level]);
  return (
    <div className="ripples" aria-hidden>
      <AnimatePresence>
        {rings.map((r) => (
          <motion.span key={r.id} className={`ripple ripple-${r.dir}`}
            initial={r.dir === "in" ? { scale: 1.55, opacity: 0 } : { scale: 0.92, opacity: 0.55 }}
            animate={r.dir === "in" ? { scale: 0.96, opacity: [0, 0.5, 0] } : { scale: 1.6, opacity: 0 }}
            transition={{ duration: 1.5, ease: r.dir === "in" ? "easeIn" : "easeOut" }}
            onAnimationComplete={() => setRings((x) => x.filter((y) => y.id !== r.id))} />
        ))}
      </AnimatePresence>
    </div>
  );
}

export default function Mascot({ mode, level, size = 260, forceSVG = false }: { mode: MascotMode; level?: LevelRef; size?: number; forceSVG?: boolean }) {
  const fallback = useRef<LevelRef>({ current: 0 });
  const lv = level ?? fallback.current;
  const [gl] = useState(() => !forceSVG && canWebGL() && !reducedMotion());
  return (
    <div className={`mascot mascot-${mode}`} style={{ width: size, height: size }}>
      <div className="mascot-aura" />
      <Ripples mode={mode} level={lv} />
      {gl ? (
        <Suspense fallback={<MascotSVG mode={mode} level={lv} size={size * 0.8} />}>
          <MascotGL mode={mode} level={lv} />
        </Suspense>
      ) : (
        <MascotSVG mode={mode} level={lv} size={size * 0.8} />
      )}
    </div>
  );
}
