import { useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { useState } from "react";
import { stagger, useToast } from "../../components/ui";
import { api } from "../../lib/api";
import { LANGUAGES } from "../../lib/config";
import { GOAL_LABEL } from "../../lib/format";
import { enablePush, pushState } from "../../lib/push";
import type { GoalType } from "../../lib/types";

export default function MePage() {
  const qc = useQueryClient();
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });
  const habits = useQuery({ queryKey: ["habits"], queryFn: api.habits });
  const [push, setPush] = useState(pushState());
  const toast = useToast();
  const p = me.data?.profile;
  const goal = me.data?.goal;
  const save = async (b: Record<string, unknown>) => {
    try { qc.setQueryData(["me"], await api.putProfile(b)); qc.invalidateQueries({ queryKey: ["today"] }); toast("Saved"); }
    catch (e) { toast((e as Error).message); }
  };
  if (!p) return null;
  const s = habits.data?.stats ?? {};
  const stat = (k: string) => (s[k] == null ? "–" : String(s[k]));

  return (
    <div className="stack" style={{ gap: 16 }}>
      <h1 className="page-title">My profile</h1>
      <section className="card stack">
        <label className="field">Name<input className="input" defaultValue={p.display_name||""} onBlur={e=>{if(e.target.value!==p.display_name)void save({display_name:e.target.value})}}/></label>
        <label className="field">Food preference<select className="input" value={p.diet_pref} onChange={e=>save({diet_pref:e.target.value})}>{Object.entries({veg:"Vegetarian",nonveg:"Non-vegetarian",eggetarian:"Eggetarian",vegan:"Vegan",jain:"Jain"}).map(([v,t])=><option key={v} value={v}>{t}</option>)}</select></label>
        <label className="field">Allergies (comma separated)<input className="input" defaultValue={p.allergies.join(", ")} onBlur={e=>save({allergies:e.target.value.split(",").map(a=>a.trim()).filter(Boolean)})}/></label>
        <label className="field">Foods you avoid<input className="input" defaultValue={p.avoided_foods?.join(", ")} onBlur={e=>save({avoided_foods:e.target.value.split(",").map(v=>v.trim()).filter(Boolean)})}/></label>
        <label className="field">Cuisines you enjoy<input className="input" defaultValue={p.cuisines?.join(", ")} onBlur={e=>save({cuisines:e.target.value.split(",").map(v=>v.trim()).filter(Boolean)})}/></label>
        <details><summary>Meal timings</summary><div className="grid2">{(["breakfast","lunch","snack","dinner"] as const).map(slot=><label className="field" key={slot}>{slot}<input className="input" type="time" defaultValue={p.meal_times?.[slot]} onBlur={e=>{const times={...p.meal_times};if(e.target.value)times[slot]=e.target.value;else delete times[slot];save({meal_times:times})}}/></label>)}</div></details>
      </section>
      <motion.div className="card stack" {...stagger(0)}>
        <b>Goal</b>
        <div className="chips">{(Object.keys(GOAL_LABEL) as GoalType[]).map((g) => (
          <button key={g} className="chip" aria-pressed={goal?.type === g} onClick={() => save({ goal_type: g })}>{GOAL_LABEL[g]}</button>))}</div>
        {goal && <p className="muted">Daily target: {goal.targets.kcal} kcal · protein {goal.targets.protein_g} g · carbs {goal.targets.carbs_g} g · fat {goal.targets.fat_g} g</p>}
      </motion.div>
      <motion.div className="card stack" {...stagger(1)}>
        <b>Voice language</b>
        <select className="input" value={p.preferred_language} onChange={(e) => save({ preferred_language: e.target.value })}>
          {LANGUAGES.filter((l) => l.code !== "auto").map((l) => <option key={l.code} value={l.code}>{l.label} · {l.native}</option>)}
        </select>
        <b>Quiet hours (no follow-ups)</b>
        <div className="grid2">
          <input className="input" type="time" defaultValue={p.quiet_start} onBlur={(e) => save({ quiet_start: e.target.value })} aria-label="Quiet from" />
          <input className="input" type="time" defaultValue={p.quiet_end} onBlur={(e) => save({ quiet_end: e.target.value })} aria-label="Quiet until" />
        </div>
      </motion.div>
      <motion.div className="card stack" {...stagger(2)}>
        <div className="row between"><b>Meal follow-ups</b><span className="pill">{push === "granted" ? "🔔 On" : push === "denied" ? "Blocked" : push === "needs-install" ? "Install app" : push === "unsupported" ? "Unsupported" : "Off"}</span></div>
        {push === "needs-install" && <p className="sub">On iPhone, tap Share → Add to Home Screen, open BiteMe.ai from there, then enable.</p>}
        {push === "denied" && <p className="sub">Notifications are blocked in browser settings for this site.</p>}
        {push === "default" && <button className="btn btn-primary" onClick={async () => { try { setPush(await enablePush()); } catch (e) { toast((e as Error).message); } }}>Enable notifications</button>}
        {push === "granted" && import.meta.env.DEV && (
          <div className="grid2">
            <button className="btn btn-soft" onClick={async () => { try { const r = await api.pushTest(); toast(r.sent ? "Sent — check your notification banner" : r.errors[0] ?? "Not sent"); } catch (e) { toast((e as Error).message); } }}>Test push</button>
            <button className="btn btn-soft" onClick={async () => { try { await api.testFollowup(); toast("Follow-up arrives in ~20–50 s"); } catch (e) { toast((e as Error).message); } }}>Test follow-up</button>
          </div>
        )}
      </motion.div>
      <motion.div className="card stack" {...stagger(3)}>
        <b>What BiteMe.ai has learned</b>
        <div className="grid2 sub">
          <span>Days logged (28d): <b>{stat("days_logged_28")}</b></span><span>Streak: <b>{stat("streak_days")}</b></span>
          <span>Avg kcal (7d): <b>{stat("avg_kcal_7")}</b></span><span>Avg protein (7d): <b>{stat("avg_protein_7")}</b></span>
          <span>Eating out: <b>{s.eat_out_share_7 != null ? `${Math.round(+(s.eat_out_share_7 as number) * 100)}%` : "–"}</b></span>
          <span>Fried share: <b>{s.fried_share_7 != null ? `${Math.round(+(s.fried_share_7 as number) * 100)}%` : "–"}</b></span>
        </div>
        <p className="muted">Profile confidence: {stat("confidence")}. Insights only shape recommendations after 3+ logged days.</p>
      </motion.div>
      <details className="spread"><summary>About your nutrition data</summary><p>INDB references are matched recipes from the Indian Nutrient Databank. AI estimates are approximate. Restaurant-declared calories, demo values and values you enter are labelled separately. Portions can vary.</p></details><details className="spread"><summary>Privacy and data</summary><p>Your profile and confirmed meals personalise suggestions. Choosing a dish does not add it to your history. Remove individual meals from daily nutrition.</p></details>
    </div>
  );
}
