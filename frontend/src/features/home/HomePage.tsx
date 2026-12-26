import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { Link, useNavigate } from "react-router-dom";
import { useVoice } from "../../App";
import Mascot from "../../components/mascot/Mascot";
import { Brand, ProgressRing, stagger } from "../../components/ui";
import { api } from "../../lib/api";
import { greeting, kcal, SLOT_LABEL } from "../../lib/format";

export default function HomePage() {
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });
  const today = useQuery({ queryKey: ["today"], queryFn: api.today });
  const voice = useVoice();
  const nav = useNavigate();
  const t = today.data;
  const name = me.data?.profile?.display_name?.split(" ")[0];
  const left = Math.max(0, Math.round(t?.remaining.kcal ?? 0));
  const f = t?.pending_followups[0];

  return (
    <div className="stack" style={{ gap: 18 }}>
      <div className="topbar"><Brand /><Link to="/me" className="icon-btn" aria-label="Profile">🙂</Link></div>

      <motion.section className="hero" {...stagger(0)}>
        <div className="stack" style={{ gap: 8 }}>
          <span className="muted" style={{ fontWeight: 800 }}>{greeting(t?.current_slot)}{name ? `, ${name}` : ""}</span>
          <h1>What are we eating{t ? ` for ${SLOT_LABEL[t.current_slot].toLowerCase()}` : ""}?</h1>
          <button className="btn btn-soft" style={{ alignSelf: "flex-start", padding: "10px 14px" }} onClick={() => voice.open()}>🎙️ Just ask me</button>
        </div>
        <button onClick={() => voice.open()} aria-label="Talk to BiteMe" style={{ marginRight: -14 }}>
          <Mascot mode="idle" size={150} />
        </button>
      </motion.section>

      {f && (
        <motion.button className="followup-card" {...stagger(1)} onClick={() => nav(`/today?log=${f.id}`)}>
          <span style={{ fontSize: 30 }}>🍽️</span>
          <span className="stack" style={{ gap: 2, flex: 1 }}><b>{f.title}</b><span className="muted">{f.top_names.slice(0, 2).join(" · ")}</span></span>
          <span className="pill" style={{ background: "var(--clay)", color: "#fff" }}>Log</span>
        </motion.button>
      )}

      <div className="grid2">
        <motion.button className="action-card action-out" {...stagger(2)} whileTap={{ scale: 0.97 }} onClick={() => nav("/scan")}>
          <span className="emoji">📸</span>
          <span><h3>Eating out?</h3><p>Snap the menu — get your Best, Better, Good.</p></span>
        </motion.button>
        <motion.button className="action-card action-home" {...stagger(3)} whileTap={{ scale: 0.97 }} onClick={() => nav("/cook")}>
          <span className="emoji">🍲</span>
          <span><h3>At home?</h3><p>Tell me your craving or what's in the fridge.</p></span>
        </motion.button>
      </div>

      {!t ? <div className="shimmer" style={{ height: 128 }} aria-label="Loading today's summary" /> : (
      <motion.div className="card row" {...stagger(4)} style={{ gap: 16 }} onClick={() => nav("/today")} role="link">
        <ProgressRing value={t.consumed.kcal} max={t.targets.kcal} size={104} stroke={11}>
          <div style={{ fontWeight: 900, fontSize: 20 }}>{kcal(t.consumed.kcal)}</div>
          <div className="muted" style={{ fontSize: 11 }}>of {kcal(t.targets.kcal)}</div>
        </ProgressRing>
        <div className="stack" style={{ gap: 6, flex: 1 }}>
          <b style={{ fontSize: 17 }}>{left} kcal left today</b>
          <span className="sub" style={{ fontSize: 14 }}>Protein {Math.round(t.consumed.protein_g)} / {t.targets.protein_g} g</span>
          {t.habit.streak_days > 1 && <span className="pill" style={{ alignSelf: "flex-start" }}>🔥 {t.habit.streak_days}-day streak</span>}
        </div>
      </motion.div>
      )}

      {t?.habit.insights.filter((i) => i.tone !== "info").slice(0, 2).map((i, k) => (
        <motion.div key={i.id} className={`insight ${i.tone}`} {...stagger(5 + k)}><span>{i.tone === "win" ? "🌟" : "🎯"}</span><span>{i.text}</span></motion.div>
      ))}
    </div>
  );
}
