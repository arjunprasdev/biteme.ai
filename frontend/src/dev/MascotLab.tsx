/* Dev-only page: /?lab=1 renders every mascot state side by side with a synthetic voice level. */
import { useEffect, useRef } from "react";
import Mascot from "../components/mascot/Mascot";
import { MODE_LABEL, type MascotMode } from "../components/mascot/types";

export default function MascotLab() {
  const lv = useRef({ current: 0 });
  useEffect(() => {
    let raf = 0;
    const t0 = performance.now();
    const f = (t: number) => { const e = t - t0; lv.current.current = Math.abs(Math.sin(e / 110)) * 0.7; raf = requestAnimationFrame(f); };
    raf = requestAnimationFrame(f);
    return () => cancelAnimationFrame(raf);
  }, []);
  const modes: MascotMode[] = ["idle", "listening", "thinking", "speaking"];
  const svg = new URLSearchParams(location.search).has("svg");
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 8, padding: 16, background: "var(--ivory)" }}>
      {modes.map((m) => (
        <div key={m} style={{ display: "grid", placeItems: "center", gap: 6 }}>
          <Mascot mode={m} level={lv.current} size={250} forceSVG={svg} />
          <b style={{ fontFamily: "system-ui" }}>{m} · {MODE_LABEL[m]}</b>
        </div>
      ))}
    </div>
  );
}
