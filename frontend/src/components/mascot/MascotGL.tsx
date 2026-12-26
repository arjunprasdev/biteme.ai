import { Canvas, useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import type { LevelRef, MascotMode } from "./types";

const C = {
  body: new THREE.Color("#C65A3E"), ring: new THREE.Color("#F2A46F"), face: new THREE.Color("#3A1D17"),
  blush: new THREE.Color("#EE8C77"), tongue: new THREE.Color("#E76F5E"), white: new THREE.Color("#FFF8F1"),
  rimIdle: new THREE.Color("#FFD7B5"), rimListen: new THREE.Color("#8FB8FF"), rimThink: new THREE.Color("#B69CFF"),
  rimSpeak: new THREE.Color("#FFB062"),
};
const damp = THREE.MathUtils.damp;

/* ---------- body: a soft, slightly squared pebble with a bite out of the top-right (from the logo) ---------- */
const BITES = [
  { x: 0.98, y: 0.58, r: 0.2 },
  { x: 0.79, y: 0.83, r: 0.21 },
  { x: 0.52, y: 1.0, r: 0.17 },
];

function shapeBody(v: THREE.Vector3): THREE.Vector3 {
  const p = 2.7;
  const r = 1 / Math.pow(Math.abs(v.x) ** p + Math.abs(v.y) ** p + Math.abs(v.z) ** p, 1 / p);
  v.multiplyScalar(r);
  v.x *= 0.9 * (1 - v.y * 0.05);
  v.y *= 1.02;
  v.z *= 0.7;
  v.x += v.y * 0.045;
  for (const b of BITES) {
    const dx = v.x - b.x, dy = v.y - b.y, d = Math.hypot(dx, dy);
    if (d < b.r && d > 1e-4) {
      const t = 1 - d / b.r;
      v.x = b.x + (dx / d) * b.r;
      v.y = b.y + (dy / d) * b.r;
      v.z *= 1 - 0.35 * t; // round the bitten edge instead of a hard wall
    }
  }
  return v;
}

function useBody() {
  return useMemo(() => {
    const geo = new THREE.SphereGeometry(1, 160, 120);
    const pos = geo.attributes.position as THREE.BufferAttribute;
    const v = new THREE.Vector3();
    for (let i = 0; i < pos.count; i++) {
      shapeBody(v.fromBufferAttribute(pos, i));
      pos.setXYZ(i, v.x, v.y, v.z);
    }
    geo.computeVertexNormals();
    // face sits on the front surface: sample its depth so features hug the body
    const mesh = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }));
    const rc = new THREE.Raycaster();
    const zAt = (x: number, y: number) => {
      rc.set(new THREE.Vector3(x, y, 5), new THREE.Vector3(0, 0, -1));
      return rc.intersectObject(mesh)[0]?.point.z ?? 0.7;
    };
    return { geo, zAt };
  }, []);
}

/* subtle living surface + voice ripples that travel inward (listening) or outward (speaking) */
function useClayMaterial(uniforms: Record<string, THREE.IUniform>) {
  return useMemo(() => {
    const m = new THREE.MeshPhysicalMaterial({ color: C.body, roughness: 0.62, metalness: 0, clearcoat: 0.25,
      clearcoatRoughness: 0.6, sheen: 0.6, sheenColor: new THREE.Color("#FFC9A8"), sheenRoughness: 0.8 });
    m.onBeforeCompile = (sh) => {
      Object.assign(sh.uniforms, uniforms);
      sh.vertexShader = sh.vertexShader
        .replace("#include <common>", `#include <common>
          uniform float uTime; uniform float uWobble; uniform float uRipple; uniform float uDir;`)
        .replace("#include <begin_vertex>", `#include <begin_vertex>
          float w = sin(position.x*2.1 + uTime*0.9) * sin(position.y*1.8 + uTime*0.7) * 0.6
                  + sin(position.z*2.4 + uTime*1.1) * 0.4;
          float rad = length(position.xy);
          float rip = sin(rad*11.0 - uDir*uTime*7.0) * smoothstep(0.15, 0.9, rad);
          transformed += normal * (w*uWobble + rip*uRipple);`);
    };
    return m;
  }, [uniforms]);
}

/* ---------- face parts ---------- */
const arcGeo = new THREE.TorusGeometry(0.085, 0.024, 10, 32, Math.PI);   // ∩ happy eye
const smileGeo = new THREE.TorusGeometry(0.11, 0.022, 10, 32, Math.PI);  // ∪ when rotated
const discGeo = new THREE.CircleGeometry(1, 40);
const halfDiscGeo = new THREE.CircleGeometry(1, 40, Math.PI, Math.PI);   // lower half: open mouth

function Mascot({ mode, level }: { mode: MascotMode; level: LevelRef }) {
  const uniforms = useMemo(() => ({ uTime: { value: 0 }, uWobble: { value: 0.012 }, uRipple: { value: 0 },
    uDir: { value: 1 } }), []);
  const { geo, zAt } = useBody();
  const mat = useClayMaterial(uniforms);
  const flat = (c: THREE.Color, o = 1) => new THREE.MeshBasicMaterial({ color: c, transparent: o < 1, opacity: o });
  const mats = useMemo(() => ({ face: flat(C.face), white: flat(C.white), blush: flat(C.blush, 0.55), tongue: flat(C.tongue),
    ring: new THREE.MeshStandardMaterial({ color: C.ring, roughness: 0.45, emissive: C.ring, emissiveIntensity: 0.15 }),
    bead: new THREE.MeshStandardMaterial({ color: "#FFF1E2", emissive: "#FFD2A8", emissiveIntensity: 0.6 }) }), []);

  const root = useRef<THREE.Group>(null!);
  const body = useRef<THREE.Group>(null!);
  const happyEyes = useRef<THREE.Group>(null!);
  const openEyes = useRef<THREE.Group>(null!);
  const pupils = useRef<THREE.Group>(null!);
  const smile = useRef<THREE.Mesh>(null!);
  const mouth = useRef<THREE.Group>(null!);
  const ring = useRef<THREE.Group>(null!);
  const beads = useRef<THREE.Group>(null!);
  const rim = useRef<THREE.PointLight>(null!);
  const s = useRef({ t: 0, blinkAt: 2.5, blink: 1, hop: 0, beadA: 0, ringSpin: 0 });

  const fz = zAt(0, 0.1) + 0.012;
  const eyeZ = zAt(0.27, 0.2) + 0.012;
  const blushZ = zAt(0.45, -0.02) + 0.006;

  useFrame((_, dtRaw) => {
    const dt = Math.min(dtRaw, 0.05);
    const st = s.current;
    st.t += dt;
    const t = st.t;
    const lv = level.current;
    uniforms.uTime.value = t;

    const L = mode === "listening", T = mode === "thinking", S = mode === "speaking", H = mode === "happy";

    // --- body pose ---
    const bob = L ? 0 : Math.sin(t * 1.3) * 0.035;
    if (H) st.hop = Math.max(st.hop, 0);
    const hop = H ? Math.abs(Math.sin(t * 6)) * 0.12 : 0;
    root.current.position.y = damp(root.current.position.y, bob + hop, 6, dt);
    body.current.rotation.x = damp(body.current.rotation.x, L ? 0.16 : T ? -0.06 : 0, 4, dt);          // lean in to listen
    body.current.rotation.z = damp(body.current.rotation.z, L ? 0.09 : S ? Math.sin(t * 2.2) * 0.03 : 0, 4, dt); // curious tilt
    body.current.rotation.y = damp(body.current.rotation.y, T ? Math.sin(t * 1.4) * 0.22 : Math.sin(t * 0.5) * 0.08, 3, dt);
    const breathe = 1 + Math.sin(t * 1.6) * 0.012;
    const sy = S ? 1 + lv * 0.07 : L ? 1.03 + lv * 0.03 : breathe;
    const sx = S ? 1 - lv * 0.035 : L ? 1.03 + lv * 0.02 : 1 / Math.sqrt(breathe);
    body.current.scale.set(damp(body.current.scale.x, sx, 12, dt), damp(body.current.scale.y, sy, 12, dt), body.current.scale.z);

    // --- surface ---
    uniforms.uWobble.value = damp(uniforms.uWobble.value, T ? 0.02 : 0.012, 3, dt);
    uniforms.uRipple.value = damp(uniforms.uRipple.value, (L || S) ? 0.004 + lv * 0.018 : 0, 8, dt);
    uniforms.uDir.value = L ? -1 : 1;

    // --- eyes ---
    const openW = L || T ? 1 : 0;
    st.blinkAt -= dt;
    if (st.blinkAt < 0) { st.blink = 0.08; st.blinkAt = 2.5 + Math.random() * 3; }
    st.blink = damp(st.blink, 1, 14, dt);
    const oe = openEyes.current, he = happyEyes.current;
    oe.scale.set(damp(oe.scale.x, openW * (1 + lv * 0.12), 10, dt), damp(oe.scale.y, openW * st.blink * (1 + lv * 0.12), 14, dt), 1);
    he.scale.setScalar(damp(he.scale.x, 1 - openW, 10, dt));
    pupils.current.position.x = damp(pupils.current.position.x, T ? 0.025 : 0, 5, dt);
    pupils.current.position.y = damp(pupils.current.position.y, T ? 0.03 : 0, 5, dt);

    // --- mouth ---
    const mOpen = S ? 0.18 + lv * 1.25 : H ? 0.9 : 0;
    mouth.current.scale.y = damp(mouth.current.scale.y, mOpen, 18, dt);
    mouth.current.scale.x = damp(mouth.current.scale.x, mOpen > 0.01 ? 1 + lv * 0.15 : 0.0001, 12, dt);
    const smileS = S || H ? 0 : L ? 0.6 : T ? 0.45 : 1;
    smile.current.scale.set(damp(smile.current.scale.x, smileS, 10, dt), damp(smile.current.scale.y, T ? smileS * 0.35 : smileS, 10, dt), 1);

    // --- ring: saturn (idle/speaking) -> halo framing the face (listening) -> spinning on edge (thinking) ---
    const r = ring.current;
    r.rotation.x = damp(r.rotation.x, L ? 0.08 : T ? -0.55 : -1.3, 3.5, dt);
    r.rotation.z = damp(r.rotation.z, L ? 0 : -0.22, 3.5, dt);
    st.ringSpin += dt * (T ? 4 : 0);
    r.rotation.y = T ? st.ringSpin : damp(r.rotation.y, 0, 3, dt);
    const rs = L ? 0.97 + lv * 0.08 : S ? 1 + lv * 0.12 : 1;
    r.scale.setScalar(damp(r.scale.x, rs, 10, dt));
    r.position.z = damp(r.position.z, L ? -0.15 : 0, 4, dt);
    r.position.y = damp(r.position.y, L ? 0.14 : T ? -0.05 : -0.22, 4, dt);   // belly-level like the logo
    mats.ring.emissiveIntensity = damp(mats.ring.emissiveIntensity, (L || S) ? 0.2 + lv * 1.1 : 0.15, 10, dt);

    // beads ride the ring: slow, gather at the top while listening, race while thinking
    st.beadA += dt * (T ? 5 : S ? 1.6 : L ? 0.0 : 0.5);
    beads.current.children.forEach((b, i) => {
      const gather = L ? 1 : 0;
      const spread = (i / 3) * Math.PI * 2;
      const a = st.beadA + spread * (1 - gather) + gather * (Math.PI / 2 + (i - 1) * 0.35);
      b.position.set(Math.cos(a) * 1.32, Math.sin(a) * 1.32, 0);
      b.scale.setScalar(1 + (S || L ? lv * 0.8 : 0));
    });

    // rim light colour tells the state even in peripheral vision
    const target = L ? C.rimListen : T ? C.rimThink : S ? C.rimSpeak : C.rimIdle;
    rim.current.color.lerp(target, 1 - Math.exp(-4 * dt));
    rim.current.intensity = damp(rim.current.intensity, (L || S) ? 14 + lv * 24 : T ? 12 : 7, 6, dt);
  });

  return (
    <>
      <hemisphereLight args={["#FFF4E8", "#E9C2A8", 1.25]} />
      <directionalLight position={[-2.5, 3, 4]} intensity={1.9} color="#FFF1E0" />
      <pointLight ref={rim} position={[1.8, 1.2, -2.2]} intensity={7} distance={8} color="#FFD7B5" />
      <group ref={root}>
        <group ref={body}>
          <mesh geometry={geo} material={mat} />
          {/* eyes: happy arcs */}
          <group ref={happyEyes}>
            {[-1, 1].map((sd) => <mesh key={sd} geometry={arcGeo} material={mats.face} position={[sd * 0.27, 0.17, eyeZ]} />)}
          </group>
          {/* eyes: open & attentive */}
          <group ref={openEyes} position={[0, 0.2, 0]} scale={[0, 0, 1]}>
            <group ref={pupils}>
              {[-1, 1].map((sd) => (
                <group key={sd} position={[sd * 0.27, 0, eyeZ]}>
                  <mesh geometry={discGeo} material={mats.face} scale={[0.085, 0.11, 1]} />
                  <mesh geometry={discGeo} material={mats.white} position={[0.03, 0.04, 0.002]} scale={0.028} />
                </group>
              ))}
            </group>
          </group>
          {/* blush */}
          {[-1, 1].map((sd) => <mesh key={sd} geometry={discGeo} material={mats.blush} position={[sd * 0.45, -0.02, blushZ]} scale={[0.085, 0.055, 1]} />)}
          {/* mouth */}
          <mesh ref={smile} geometry={smileGeo} material={mats.face} position={[0, -0.02, fz]} rotation={[0, 0, Math.PI]} />
          <group ref={mouth} position={[0, -0.03, fz]} scale={[0.0001, 0, 1]}>
            <mesh geometry={halfDiscGeo} material={mats.face} scale={[0.15, 0.16, 1]} />
            <mesh geometry={halfDiscGeo} material={mats.tongue} position={[0, -0.075, 0.002]} scale={[0.08, 0.07, 1]} />
          </group>
        </group>
        {/* orbit ring with beads */}
        <group ref={ring} rotation={[-1.3, 0, -0.22]} position={[0, -0.22, 0]}>
          <mesh material={mats.ring}><torusGeometry args={[1.32, 0.042, 20, 160]} /></mesh>
          <group ref={beads}>
            {[0, 1, 2].map((i) => <mesh key={i} material={mats.bead}><sphereGeometry args={[0.055, 16, 16]} /></mesh>)}
          </group>
        </group>
      </group>
    </>
  );
}

export default function MascotGL({ mode, level }: { mode: MascotMode; level: LevelRef }) {
  return (
    <Canvas dpr={[1, 2]} camera={{ position: [0, 0.05, 4.4], fov: 38 }} gl={{ antialias: true, alpha: true, preserveDrawingBuffer: true }}
      style={{ background: "transparent" }}>
      <Mascot mode={mode} level={level} />
    </Canvas>
  );
}
