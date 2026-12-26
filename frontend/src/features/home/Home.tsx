import { motion } from "framer-motion";
import { useNavigate } from "react-router-dom";
import Morph from "../../components/morph/Morph";
import Ring from "../../components/ui/Ring";
import { ICamera, IMic, IPot } from "../../components/ui/icons";
import { useAuth } from "../../lib/auth";
import { greeting, slotLabel } from "../../lib/format";
import { useVoice } from "../voice/VoiceContext";

const container = { hidden: {}, show: { transition: { staggerChildren: 0.07 } } };
const item = { hidden: { opacity: 0, y: 18 }, show: { opacity: 1, y: 0, transition: { type: "spring", stiffness: 240, damping: 24 } } } as const;

export default function Home() {
  const { me } = useAuth();
  const voice = useVoice();
  const nav = useNavigate();
  const ctx = me?.context;
  const name = me?.profile.display_name?.split(" ")[0];
  const target = ctx?.targets?.kcal ?? 0, eaten = ctx?.today.kcal ?? 0;
  const bubble = ctx ? `${slotLabel(ctx.meal_slot)} budget: ~${Math.round(ctx.meal_budget.kcal)} kcal. Eating out?` : "Tap me to talk!";

  return (
    <motion.div className="stack" style={{ gap: 18 }} variants={container} initial="hidden" animate="show">
      <motion.div variants={item}>
        <p className="muted" style={{ fontWeight: 800 }}>{greeting()}{name ? `, ${name}` : ""} 👋</p>
        <h1>What are we eating?</h1>
      </motion.div>

      <motion.div variants={item} className="hero">
        <Morph size="min(74vw, 300px)" onTap={() => voice.open()} label="Talk to BiteMe" />
        <motion.div className="hero__bubble" initial={{ scale: 0, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ delay: 0.7, type: "spring" }}>{bubble}</motion.div>
        {ctx?.targets && (
          <motion.div className="orbit" style={{ left: 0, bottom: "14%" }} initial={{ opacity: 0, x: -20 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.9 }}>
            <b>{Math.round(ctx.remaining.kcal)}</b><span>kcal left</span>
          </motion.div>
        )}
        {ctx?.targets && (
          <motion.div className="orbit" style={{ right: 0, bottom: "6%" }} initial={{ opacity: 0, x: 20 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 1.05 }}>
            <b>{Math.round(ctx.remaining.protein_g)}g</b><span>protein to go</span>
          </motion.div>
        )}
      </motion.div>

      <motion.div variants={item} className="action-grid">
        <button className="action action--scan" onClick={() => nav("/scan")}>
          <span className="action__icon"><ICamera width={24} /></span>
          <span><h2 style={{ color: "#fff" }}>Scan a menu</h2><span className="muted small">Best, better & good picks for your goal</span></span>
          <img className="deco" src="/brand/biteme-mark.png" alt="" style={{ filter: "brightness(1.6) saturate(.4)", opacity: 0.35 }} />
        </button>
        <button className="action action--talk" onClick={() => voice.open()}>
          <span className="action__icon"><IMic width={22} color="#6C5CE0" /></span>
          <span><h3>Talk to me</h3><span className="tiny muted">Any Indian language</span></span>
        </button>
        <button className="action action--home" onClick={() => nav("/soon/home-meal")}>
          <span className="action__icon"><IPot width={22} color="#C77F1E" /></span>
          <span><h3>Cook at home <span className="soon">SOON</span></h3><span className="tiny muted">What to make tonight</span></span>
        </button>
      </motion.div>

      {ctx?.targets && (
        <motion.div variants={item} className="card row" style={{ gap: 16 }}>
          <Ring value={eaten} max={target} size={92} stroke={10} label={`${Math.round((eaten / Math.max(target, 1)) * 100)}%`} />
          <div className="stack" style={{ gap: 4 }}>
            <h3>Today</h3>
            <p className="muted small">{Math.round(eaten)} of {target} kcal · meal logging arrives in the next update.</p>
          </div>
        </motion.div>
      )}
    </motion.div>
  );
}
