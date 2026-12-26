import { lazy, Suspense, useMemo, useRef, useState } from "react";
import { motion } from "framer-motion";
import type { MorphMode, MorphPalette } from "./LivingMorph";
import { haptic } from "../../lib/format";

const LivingMorph = lazy(() => import("./LivingMorph"));

function webglOK() {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch { return false; }
}

interface Props {
  mode?: MorphMode; palette?: MorphPalette; size?: number | string; level?: React.RefObject<number>;
  onTap?: () => void; label?: string;
}

/** BiteMe's living morph. Real WebGL shader blob, CSS fallback for reduced motion / no WebGL. */
export default function Morph({ mode = "idle", palette = "clay", size = 260, level, onTap, label = "BiteMe" }: Props) {
  const reduced = useMemo(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches, []);
  const use3d = useMemo(() => !reduced && webglOK(), [reduced]);
  const poke = useRef(0);
  const [pressed, setPressed] = useState(false);
  const dim = typeof size === "number" ? `${size}px` : size;

  return (
    <motion.button
      type="button" aria-label={label} className={`morph morph--${palette} morph--${mode}`}
      style={{ width: dim, height: dim }}
      onPointerDown={() => { setPressed(true); poke.current = 1; haptic(8); }}
      onPointerUp={() => setPressed(false)} onPointerLeave={() => setPressed(false)}
      onClick={onTap}
      animate={{ scale: pressed ? 0.94 : 1 }} transition={{ type: "spring", stiffness: 380, damping: 18 }}
    >
      <span className="morph__halo" aria-hidden />
      <span className="morph__shadow" aria-hidden />
      {use3d ? (
        <Suspense fallback={<span className="morph__css" aria-hidden />}>
          <span className="morph__canvas"><LivingMorph mode={mode} palette={palette} level={level} poke={poke} /></span>
        </Suspense>
      ) : (
        <span className="morph__css" aria-hidden />
      )}
    </motion.button>
  );
}
