import { useMemo, useRef } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import * as THREE from "three";
import { fragmentShader, vertexShader } from "./shaders";

export type MorphMode = "idle" | "listening" | "thinking" | "speaking" | "happy";
export type MorphPalette = "clay" | "aurora";

const MODES: Record<MorphMode, { amp: number; freq: number; speed: number; swirl: number }> = {
  idle: { amp: 0.2, freq: 1.15, speed: 0.32, swirl: 0.05 },
  listening: { amp: 0.2, freq: 1.35, speed: 0.6, swirl: 0.15 },
  thinking: { amp: 0.11, freq: 2.1, speed: 1.15, swirl: 0.9 },
  speaking: { amp: 0.17, freq: 1.25, speed: 0.55, swirl: 0.1 },
  happy: { amp: 0.24, freq: 1.0, speed: 0.8, swirl: 0.3 },
};
const PALETTES: Record<MorphPalette, { c1: string; c2: string; c3: string; iri: number }> = {
  clay: { c1: "#F7B892", c2: "#DE6F4E", c3: "#FFF0E2", iri: 0.22 },
  aurora: { c1: "#B9E6FF", c2: "#C6B3FF", c3: "#A6F3D8", iri: 0.85 },
};

interface Props { mode: MorphMode; palette: MorphPalette; level?: React.RefObject<number>; poke?: React.RefObject<number> }

function Blob({ mode, palette, level, poke }: Props) {
  const mesh = useRef<THREE.Mesh>(null);
  const time = useRef(0);
  const uniforms = useMemo(() => ({
    uTime: { value: 0 }, uAmp: { value: 0.15 }, uFreq: { value: 1.05 }, uLevel: { value: 0 }, uPoke: { value: 0 },
    uSwirl: { value: 0 }, uGlow: { value: 0 },
    uC1: { value: new THREE.Color(PALETTES[palette].c1) }, uC2: { value: new THREE.Color(PALETTES[palette].c2) },
    uC3: { value: new THREE.Color(PALETTES[palette].c3) }, uIri: { value: PALETTES[palette].iri },
  }), []); // eslint-disable-line react-hooks/exhaustive-deps
  const targets = useMemo(() => ({ c1: new THREE.Color(), c2: new THREE.Color(), c3: new THREE.Color() }), []);

  useFrame((state, dt) => {
    const m = MODES[mode]; const p = PALETTES[palette];
    const k = 1 - Math.pow(0.0015, dt); // frame-rate independent easing
    const lvl = level?.current ?? 0;
    time.current += dt * (m.speed + lvl * 0.8);
    uniforms.uTime.value = time.current;
    uniforms.uAmp.value += (m.amp + lvl * 0.06 - uniforms.uAmp.value) * k;
    uniforms.uFreq.value += (m.freq - uniforms.uFreq.value) * k;
    uniforms.uSwirl.value += (m.swirl - uniforms.uSwirl.value) * k;
    uniforms.uLevel.value += (lvl - uniforms.uLevel.value) * Math.min(1, dt * 18);
    uniforms.uGlow.value += ((mode === "speaking" ? lvl : 0) - uniforms.uGlow.value) * k;
    if (poke) { uniforms.uPoke.value = poke.current ?? 0; poke.current = Math.max(0, (poke.current ?? 0) - dt * 1.6); }
    targets.c1.set(p.c1); targets.c2.set(p.c2); targets.c3.set(p.c3);
    uniforms.uC1.value.lerp(targets.c1, k); uniforms.uC2.value.lerp(targets.c2, k); uniforms.uC3.value.lerp(targets.c3, k);
    uniforms.uIri.value += (p.iri - uniforms.uIri.value) * k;
    if (mesh.current) {
      const px = state.pointer.x, py = state.pointer.y;
      mesh.current.rotation.y += dt * 0.12;
      mesh.current.rotation.x += (py * -0.25 - mesh.current.rotation.x) * k * 0.6;
      mesh.current.rotation.z += (px * 0.15 - mesh.current.rotation.z) * k * 0.6;
      const s = 1 + Math.sin(time.current * 1.4) * 0.015 + lvl * 0.04;
      mesh.current.scale.setScalar(s);
    }
  });

  return (
    <mesh ref={mesh}>
      <icosahedronGeometry args={[1, 48]} />
      <shaderMaterial vertexShader={vertexShader} fragmentShader={fragmentShader} uniforms={uniforms} />
    </mesh>
  );
}

export default function LivingMorph(props: Props) {
  return (
    <Canvas dpr={[1, 2]} camera={{ position: [0, 0, 3.4], fov: 34 }} gl={{ antialias: true, alpha: true, powerPreference: "high-performance" }}>
      <Blob {...props} />
    </Canvas>
  );
}
