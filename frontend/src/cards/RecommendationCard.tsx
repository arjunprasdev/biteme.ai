import { motion } from "framer-motion";
import { useState } from "react";
import type { RecommendationData } from "../lib/types";
import { slotLabel } from "../lib/format";
import DishCard from "./DishCard";

const BUCKETS = [
  { key: "best", title: "Best for you", cls: "b-best", emoji: "🌟" },
  { key: "better", title: "Better", cls: "b-better", emoji: "👍" },
  { key: "good", title: "Good", cls: "b-good", emoji: "🙂" },
] as const;

export default function RecommendationCard({ data, mode = "full" }: { data: RecommendationData; mode?: "full" | "compact" }) {
  const [showRest, setShowRest] = useState(false);
  if (mode === "compact") {
    const top = [...data.best, ...data.better].slice(0, 4);
    return (
      <div className="stack" style={{ gap: 8 }}>
        <div className="row between"><h3>{data.relative_best ? "Best available here" : "Your picks"}</h3>
          <span className="badge tier">{slotLabel(data.meal_slot)} · ~{data.meal_budget_kcal} kcal</span></div>
        <div className="compact-rail">{top.map((it, i) => <DishCard key={it.id} item={it} highlight={it.bucket === "best"} index={i} />)}</div>
      </div>
    );
  }
  return (
    <div className="stack" style={{ gap: 22 }}>
      <motion.div className="card" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
        <div className="row between">
          <div>
            <p className="tiny muted" style={{ fontWeight: 800, textTransform: "uppercase", letterSpacing: ".06em" }}>{slotLabel(data.meal_slot)} budget</p>
            <h2>~{data.meal_budget_kcal} kcal</h2>
          </div>
          <div style={{ textAlign: "right" }}>
            <p className="tiny muted">{data.total_items} dishes read</p>
            {data.restaurant_name && <p style={{ fontWeight: 800 }}>{data.restaurant_name}</p>}
          </div>
        </div>
        {data.relative_best && <p className="notice" style={{ marginTop: 12 }}>Nothing here is a perfect fit, so this is the best available. Check the tips to make it lighter.</p>}
      </motion.div>
      {BUCKETS.map((b) => {
        const items = data[b.key];
        if (!items.length) return null;
        return (
          <section className="bucket" key={b.key}>
            <div className="bucket__head"><span>{b.emoji}</span><h3 className={b.cls}>{b.title}</h3><span className="tiny muted">({items.length})</span></div>
            {items.map((it, i) => <DishCard key={it.id} item={it} highlight={b.key === "best"} index={i} />)}
          </section>
        );
      })}
      {(data.others.length > 0 || data.excluded.length > 0) && (
        <div className="stack">
          <button className="btn btn--soft" onClick={() => setShowRest((s) => !s)}>{showRest ? "Hide" : `Show ${data.others.length + data.excluded.length} more`}</button>
          {showRest && <>
            {data.others.map((it, i) => <DishCard key={it.id} item={it} index={i} />)}
            {data.excluded.map((it) => (
              <div key={it.id} className="dish excluded row between"><span>{it.name}</span><span className="badge tier">{it.excluded_reason}</span></div>
            ))}
          </>}
        </div>
      )}
      <p className="tiny muted center" style={{ textAlign: "center" }}>Estimates, not medical advice. Values marked “Reference recipe” come from the Indian Nutrient Databank (INDB).</p>
    </div>
  );
}
