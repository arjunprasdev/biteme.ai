import { motion } from "framer-motion";
import type { Card, IntakeSummary } from "../lib/types";
import RecommendationCard from "./RecommendationCard";
import Ring from "../components/ui/Ring";
import { slotLabel } from "../lib/format";

function IntakeCard({ data }: { data: IntakeSummary }) {
  const target = data.targets?.kcal ?? 0, eaten = data.today.kcal ?? 0;
  return (
    <div className="row" style={{ gap: 16 }}>
      <Ring value={eaten} max={target} size={96} stroke={10} label={`${Math.round(eaten)}`} sub={`of ${target}`} />
      <div className="stack" style={{ gap: 4 }}>
        <h3>{Math.round(data.remaining.kcal)} kcal left today</h3>
        <p className="muted small">{slotLabel(data.meal_slot)}: aim for ~{Math.round(data.meal_budget.kcal)} kcal and {Math.round(data.meal_budget.protein_g)} g protein.</p>
      </div>
    </div>
  );
}

/** One renderer for every card type: used by pages (full) and the voice overlay (compact). */
export default function EnvelopeRenderer({ cards, mode = "full", onOption }: { cards: Card[]; mode?: "full" | "compact"; onOption?: (o: string) => void }) {
  return (
    <>
      {cards.map((c, i) => (
        <motion.div key={`${c.type}-${i}`} className={mode === "compact" ? "card" : ""} initial={{ opacity: 0, y: 30 }} animate={{ opacity: 1, y: 0 }}
          transition={{ type: "spring", stiffness: 220, damping: 26, delay: i * 0.08 }}>
          {c.type === "recommendation" && <RecommendationCard data={c.data} mode={mode} />}
          {c.type === "intake_summary" && <IntakeCard data={c.data} />}
          {c.type === "clarify" && (
            <div className="row wrap">{c.data.options.map((o) => <button key={o} className="chip" onClick={() => onOption?.(o)}>{o}</button>)}</div>
          )}
          {(c.type === "info" || c.type === "error") && (
            <div className={c.type === "error" ? "notice notice--err" : "notice"}>{c.data.title && <b>{c.data.title} </b>}{c.data.message}</div>
          )}
        </motion.div>
      ))}
    </>
  );
}
