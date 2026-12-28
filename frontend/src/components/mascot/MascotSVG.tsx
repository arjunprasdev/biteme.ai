import { useEffect, useRef } from "react";
import type { LevelRef, MascotMode } from "./types";

/** Lightweight 2D twin of the 3D mascot: same silhouette, same state language. Used for reduced motion,
 *  devices without WebGL, and small avatars. */
export const BODY_PATH =
  "M62 28 C40 28 30 42 31 64 L36 150 C37 168 48 177 66 177 L138 177 C158 177 170 166 170 146 L170 106 " +
  "C158 107 149 98 151 86 C139 87 130 77 133 64 C121 64 113 54 116 41 C116 35 113 29 106 29 Z";

export default function MascotSVG({
  mode,
  level,
  size = 220,
}: {
  mode: MascotMode;
  level?: LevelRef;
  size?: number;
}) {
  const mouth = useRef<SVGGElement>(null);
  useEffect(() => {
    if (mode !== "speaking" || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      if (mouth.current)
        mouth.current.style.transform = mode === "happy" || mode === "speaking" ? "scaleY(1)" : "scaleY(0)";
      return;
    }
    let raf = 0;
    const tick = () => {
      const lv = level?.current ?? 0;
      if (mouth.current) mouth.current.style.transform = `scaleY(${0.2 + lv * 1.3})`;
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [mode, level]);
  const open = mode === "listening" || mode === "thinking";
  return (
    <svg className={`mascot-svg m-${mode}`} viewBox="0 0 200 200" width={size} height={size} aria-hidden>
      <defs>
        <radialGradient id="clay" cx="35%" cy="30%" r="80%">
          <stop offset="0" stopColor="var(--sage-soft)" />
          <stop offset="0.6" stopColor="var(--sage)" />
          <stop offset="1" stopColor="var(--verified)" />
        </radialGradient>
      </defs>
      <g className="ms-ring-back">
        <path
          d="M18 128 A86 26 -10 0 1 184 98"
          fill="none"
          stroke="var(--apricot)"
          strokeWidth="7"
          strokeLinecap="round"
        />
      </g>
      <g className="ms-body">
        <path d={BODY_PATH} fill="url(#clay)" />
        <g className="ms-eyes-happy" opacity={open ? 0 : 1}>
          <path
            d="M66 86 q12 -14 24 0"
            stroke="var(--forest-deep)"
            strokeWidth="6"
            fill="none"
            strokeLinecap="round"
          />
          <path
            d="M110 86 q12 -14 24 0"
            stroke="var(--forest-deep)"
            strokeWidth="6"
            fill="none"
            strokeLinecap="round"
          />
        </g>
        <g className="ms-eyes-open" opacity={open ? 1 : 0}>
          <ellipse cx="78" cy="82" rx="9" ry="12" fill="var(--forest-deep)" />
          <circle cx="81" cy="77" r="3" fill="var(--pearl)" />
          <ellipse cx="122" cy="82" rx="9" ry="12" fill="var(--forest-deep)" />
          <circle cx="125" cy="77" r="3" fill="var(--pearl)" />
        </g>
        <ellipse cx="58" cy="104" rx="9" ry="6" fill="var(--blush)" opacity=".6" />
        <ellipse cx="142" cy="104" rx="9" ry="6" fill="var(--blush)" opacity=".6" />
        <path
          className="ms-smile"
          d={mode === "gentle-concern" ? "M86 112 q14 -9 28 -3" : "M86 104 q14 14 28 0"}
          stroke="var(--forest-deep)"
          strokeWidth="5"
          fill="none"
          strokeLinecap="round"
          opacity={mode === "speaking" || mode === "happy" ? 0 : 1}
        />
        <g
          ref={mouth}
          className="ms-mouth"
          style={{ transformOrigin: "100px 104px", transform: "scaleY(0)" }}
        >
          <path d="M84 104 h32 a16 17 0 0 1 -32 0 z" fill="var(--forest-deep)" />
          <ellipse cx="100" cy="114" rx="8" ry="5" fill="var(--apricot)" />
        </g>
      </g>
      <g className="ms-ring-front">
        <path
          d="M184 98 A86 26 -10 0 1 18 128"
          fill="none"
          stroke="var(--apricot)"
          strokeWidth="7"
          strokeLinecap="round"
        />
      </g>
    </svg>
  );
}
