import { motion } from "framer-motion";
import { useState } from "react";
import type { RankedItem } from "../lib/types";
import { tierLabel } from "../lib/format";

export default function DishCard({ item, highlight = false, index = 0 }: { item: RankedItem; highlight?: boolean; index?: number }) {
  const [open, setOpen] = useState(highlight);
  const n = item.nutrition;
  const showOrig = item.name_original && item.name_original.toLowerCase() !== item.name.toLowerCase();
  return (
    <motion.article layout className={`dish ${highlight ? "dish--best" : ""}`}
      initial={{ opacity: 0, y: 16, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }}
      transition={{ delay: 0.06 * index, type: "spring", stiffness: 260, damping: 24 }}
      onClick={() => setOpen((o) => !o)} role="button" tabIndex={0} aria-expanded={open}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && setOpen((o) => !o)}>
      <div className="dish__top">
        <div className="stack" style={{ gap: 2 }}>
          <div className="row" style={{ gap: 8 }}>
            {item.veg != null && <span className={`veg ${item.veg ? "" : "veg--non"}`} aria-label={item.veg ? "Vegetarian" : "Non-vegetarian"} />}
            <span className="dish__name">{item.name}</span>
          </div>
          {showOrig && <span className="dish__orig">{item.name_original}</span>}
        </div>
        <div className="stack" style={{ gap: 4, alignItems: "flex-end" }}>
          <span className="kcal">{n.kcal_low}–{n.kcal_high} <small className="muted">kcal</small></span>
          {item.price && <span className="tiny muted">{item.price}</span>}
        </div>
      </div>
      {item.reason && <p className="reason">{item.reason}</p>}
      <motion.div initial={false} animate={{ height: open ? "auto" : 0, opacity: open ? 1 : 0 }} style={{ overflow: "hidden" }}>
        <div className="macro">
          <div><b>{n.protein_g != null ? `${Math.round(n.protein_g)} g` : "–"}</b>Protein</div>
          <div><b>{n.carbs_g != null ? `${Math.round(n.carbs_g)} g` : "–"}</b>Carbs</div>
          <div><b>{n.fat_g != null ? `${Math.round(n.fat_g)} g` : "–"}</b>Fat</div>
        </div>
        {item.adjustments.map((a) => <div className="tip" key={a}>✨ {a}</div>)}
        <div className="row wrap" style={{ marginTop: 10, gap: 6 }}>
          <span className={`badge tier tier--${n.tier}`}>{tierLabel[n.tier]}</span>
          {n.serving_desc && <span className="badge tier">{n.serving_desc}</span>}
        </div>
      </motion.div>
    </motion.article>
  );
}
