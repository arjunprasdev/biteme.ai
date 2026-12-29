import { useEffect, useRef } from "react";
import type { MascotState } from "../../lib/voice/protocol";

const reduced = () => typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/**
 * 2D blob mascot. Shape is a soft, slightly asymmetric round blob (not irregular). Motion is driven only by real
 * signals: mic level (listening ring + lean-in), task steps (thinking orbit), TTS amplitude (speaking pulse).
 */
export default function BlobMascot({ state, micLevel, ttsLevel, size = 168 }: {
  state: MascotState; micLevel: () => number; ttsLevel: () => number; size?: number;
}) {
  const body = useRef<SVGGElement | null>(null);
  const ring = useRef<SVGCircleElement | null>(null);
  const mouth = useRef<SVGEllipseElement | null>(null);

  useEffect(() => {
    let raf = 0;
    let smooth = 0;
    const still = reduced();
    const tick = () => {
      const target = state === "speaking" ? ttsLevel() : state === "listening" ? micLevel() : 0;
      smooth += (target - smooth) * 0.25;
      const lvl = still ? 0 : smooth;
      if (body.current) {
        const lean = state === "listening" ? 4 + lvl * 6 : 0;
        const scale = 1 + (state === "speaking" ? lvl * 0.08 : state === "listening" ? lvl * 0.04 : 0);
        body.current.setAttribute("transform", `translate(100 ${100 - lean}) rotate(${state === "listening" ? -4 : 0}) scale(${scale.toFixed(3)} ${(scale * (1 - lvl * 0.02)).toFixed(3)}) translate(-100 -100)`);
      }
      if (ring.current) {
        ring.current.setAttribute("r", (78 + (state === "listening" ? lvl * 16 : 0)).toFixed(1));
        ring.current.setAttribute("opacity", state === "listening" ? (0.25 + lvl * 0.6).toFixed(2) : "0");
      }
      if (mouth.current) mouth.current.setAttribute("ry", (state === "speaking" ? 2 + lvl * 9 : 2).toFixed(1));
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [state, micLevel, ttsLevel]);

  return (
    <svg className={`vl-mascot vl-${state}`} width={size} height={size} viewBox="0 0 200 200" role="img"
      aria-label={state === "idle" ? "BiteMe.ai" : `BiteMe.ai is ${state}`}>
      <defs>
        <radialGradient id="vlBlob" cx="38%" cy="32%" r="75%">
          <stop offset="0%" stopColor="#ffe3c4" />
          <stop offset="55%" stopColor="#f6a46b" />
          <stop offset="100%" stopColor="#e07a4f" />
        </radialGradient>
      </defs>
      <circle ref={ring} cx="100" cy="104" r="78" fill="none" stroke="#f6a46b" strokeWidth="4" opacity="0" />
      <g ref={body}>
        <path fill="url(#vlBlob)"
          d="M100 30c36 0 64 22 66 58 2 38-24 74-66 76-42 2-70-28-68-68 2-38 30-66 68-66z" />
        <ellipse cx="80" cy="66" rx="16" ry="9" fill="#fff" opacity=".35" />
        <g className="vl-eyes">
          <ellipse cx="82" cy="98" rx="6" ry="8" fill="#3b2418" />
          <ellipse cx="118" cy="98" rx="6" ry="8" fill="#3b2418" />
        </g>
        <ellipse ref={mouth} cx="100" cy="124" rx="9" ry="2" fill="#3b2418" />
      </g>
      <g className="vl-orbit" aria-hidden="true">
        <circle cx="100" cy="22" r="5" fill="#b9a3ff" />
        <circle cx="178" cy="100" r="4" fill="#8fd6c2" />
        <circle cx="22" cy="100" r="4" fill="#ffc98b" />
      </g>
    </svg>
  );
}
