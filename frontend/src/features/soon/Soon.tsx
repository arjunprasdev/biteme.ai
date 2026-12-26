import { motion } from "framer-motion";
import { useParams } from "react-router-dom";
import Morph from "../../components/morph/Morph";
const COPY: Record<string, { t: string; d: string }> = {
  "home-meal": { t: "Cook at home", d: "Tell me what you're craving or what's in your kitchen. I'll suggest portions and small tweaks that fit your goal." },
  today: { t: "Today's intake", d: "Log meals by voice or tap, see your rings fill up, and answer my 2-hour check-ins." },
};
export default function Soon() {
  const { what = "today" } = useParams();
  const c = COPY[what] || COPY.today;
  return (
    <motion.div className="stack center" style={{ gap: 14, paddingTop: 30, textAlign: "center" }} initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
      <Morph size={180} mode="thinking" />
      <span className="soon">NEXT UPDATE</span><h1>{c.t}</h1><p className="muted" style={{ maxWidth: 360 }}>{c.d}</p>
    </motion.div>
  );
}
