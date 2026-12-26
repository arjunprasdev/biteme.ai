import { motion } from "framer-motion";
import { useState } from "react";
import { api } from "../lib/api";
import { g, kcal, PROV_LABEL } from "../lib/format";
import type { Envelope, RecoItem, Tier } from "../lib/types";
import { stagger, useToast } from "./ui";

const TIER_META: Record<Tier, { label: string; color: string; hint: string }> = {
  best: { label: "Best", color: "var(--best)", hint: "Fits your goal and today's budget" },
  better: { label: "Better", color: "var(--better)", hint: "Solid choices" },
  good: { label: "Good", color: "var(--good)", hint: "Fine with a small tweak" },
};

export function RecoCard({ item, i, onAte, compact }: { item: RecoItem; i: number; onAte?: (it: RecoItem) => void; compact?: boolean }) {
  const n = item.nutrition;
  const est = item.provenance === "estimate";
  return (
    <motion.article className={`reco ${item.tier}`} {...stagger(i)} layout>
      {item.tier === "best" && item.rank === 1 && <span className="badge-best">TOP PICK</span>}
      <div className="row between" style={{ paddingRight: item.tier === "best" && item.rank === 1 ? 84 : 0 }}>
        <h4>{item.name}</h4>
        {item.price != null && <span className="muted" style={{ fontWeight: 800 }}>₹{item.price}</span>}
      </div>
      <div className="nums">
        <span className="num k">{est ? "≈" : ""}{kcal(n.kcal)} kcal</span>
        <span className="num">P {g(n.protein_g)}</span>
        <span className="num">C {g(n.carbs_g)}</span>
        <span className="num">F {g(n.fat_g)}</span>
        {!compact && n.fibre_g > 0 && <span className="num">Fibre {g(n.fibre_g)}</span>}
      </div>
      {!compact && <ul>{item.reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
      {item.tweaks[0] && <div className="tweak">💡 {item.tweaks[0]}</div>}
      <div className="row between" style={{ marginTop: 10 }}>
        <span className={`prov ${est ? "est" : ""}`}>{est ? "✦" : "●"} {PROV_LABEL[item.provenance]}{item.serving_desc ? ` · ${item.serving_desc}` : ""}</span>
        {onAte && <button className="btn btn-soft" style={{ padding: "8px 12px", fontSize: 13 }} onClick={() => onAte(item)}>I'm having this</button>}
      </div>
    </motion.article>
  );
}

export default function EnvelopeView({ env, compact = false, onLogged }: { env: Envelope; compact?: boolean; onLogged?: () => void }) {
  const toast = useToast();
  const [showExcluded, setShowExcluded] = useState(false);
  const [logged, setLogged] = useState<string | null>(null);
  const ate = async (it: RecoItem) => {
    try {
      await api.logMeal({ slot: env.context.slot ?? "lunch", location: env.kind === "restaurant" ? "restaurant" : "home", source: "reco",
        reco_session_id: env.session_id, items: [{ name: it.name, food_id: it.food_id, reco_item_id: it.id, servings: 1, quantity_g: null,
          nutrition: it.nutrition, provenance: it.provenance, confidence: it.confidence }] });
      setLogged(it.name);
      toast(`Logged ${it.name} 🎉`);
      onLogged?.();
    } catch (e) { toast((e as Error).message); }
  };
  let idx = 0;
  const tiers = (["best", "better", "good"] as Tier[]).filter((t) => env.tiers[t]?.length);
  return (
    <div className="stack">
      {!compact && (
        <motion.div {...stagger(0)}>
          <h2 style={{ fontSize: 22, fontWeight: 900 }}>{env.headline}</h2>
          <p className="sub" style={{ marginTop: 6 }}>{env.summary}</p>
        </motion.div>
      )}
      {tiers.length === 0 && <div className="card sub">No suitable options found. Try another dish or add ingredients.</div>}
      {tiers.map((t) => (
        <section key={t} className="stack" style={{ gap: 10 }}>
          <div className="tier-head"><span className="sw" style={{ background: TIER_META[t].color }} />{TIER_META[t].label}
            <span className="muted" style={{ textTransform: "none", letterSpacing: 0, fontWeight: 600 }}>· {TIER_META[t].hint}</span></div>
          {(compact ? env.tiers[t].slice(0, 1) : env.tiers[t]).map((it) => <RecoCard key={it.id ?? it.name} item={it} i={idx++} compact={compact}
            onAte={!compact && !logged ? ate : undefined} />)}
        </section>
      ))}
      {!compact && env.excluded.length > 0 && (
        <button className="btn btn-ghost" onClick={() => setShowExcluded((s) => !s)}>
          {showExcluded ? "Hide" : "Show"} {env.excluded.length} filtered out
        </button>
      )}
      {showExcluded && <div className="card tight sub">{env.excluded.map((e) => <div key={e.name}>• {e.name} — {e.reason}</div>)}</div>}
      {!compact && env.followup && !logged && (
        <p className="muted" style={{ textAlign: "center" }}>⏰ We'll check in around {new Date(env.followup.due_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })} to log what you actually ate.</p>
      )}
      {!compact && env.disclaimers.map((d) => <p key={d} className="muted" style={{ textAlign: "center" }}>{d}</p>)}
    </div>
  );
}
