import { AnimatePresence, motion } from "framer-motion";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import Morph from "../../components/morph/Morph";
import Count from "../../components/ui/Count";
import { api } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { haptic, LANGS } from "../../lib/format";
import { enablePush, isIOS, isStandalone } from "../../lib/push";
import type { GoalType, Targets } from "../../lib/types";

const GOALS: { id: GoalType; emoji: string; title: string; sub: string }[] = [
  { id: "weight_loss", emoji: "🌿", title: "Lose weight", sub: "Gentle deficit, never below your BMR" },
  { id: "high_protein", emoji: "💪", title: "More protein", sub: "Hit protein without overeating" },
  { id: "muscle_gain", emoji: "🏋️", title: "Build muscle", sub: "Small surplus, high protein" },
  { id: "diabetes_aware", emoji: "🩺", title: "Steady sugar", sub: "Fibre-first, fewer refined carbs" },
  { id: "maintain", emoji: "⚖️", title: "Stay balanced", sub: "Keep where you are, eat well" },
];
const DIETS = [["veg", "Vegetarian"], ["nonveg", "Non-veg"], ["eggetarian", "Eggetarian"], ["vegan", "Vegan"], ["jain", "Jain"], ["any", "No preference"]];
const ALLERGIES = ["peanut", "nuts", "dairy", "gluten", "egg", "shellfish", "soy", "sesame"];
const ACTIVITY = [["sedentary", "Mostly sitting"], ["light", "Light"], ["moderate", "Moderate"], ["active", "Active"], ["very_active", "Very active"]];
const YEAR = new Date().getFullYear();

export default function Onboarding() {
  const nav = useNavigate();
  const { me, refresh } = useAuth();
  const p = me?.profile;
  const [step, setStep] = useState(0);
  const [dir, setDir] = useState(1);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [f, setF] = useState({
    display_name: p?.display_name || "", birth_year: p?.birth_year ? String(p.birth_year) : "", sex: p?.sex || "",
    height_cm: p?.height_cm ? String(p.height_cm) : "", weight_kg: p?.weight_kg ? String(p.weight_kg) : "",
    activity_level: p?.activity_level || "light", diet: p?.diet || "veg", allergies: p?.allergies || [] as string[],
    dislikes: (p?.dislikes || []).join(", "), language_code: p?.language_code || "en-IN",
  });
  const [goal, setGoal] = useState<GoalType>(me?.goal?.type || "weight_loss");
  const [targets, setTargets] = useState<(Targets & { bmr: number }) | null>(null);
  const [pushState, setPushState] = useState<string | null>(null);
  const set = (k: keyof typeof f, v: unknown) => setF((x) => ({ ...x, [k]: v }));
  const TOTAL = 6;
  const go = (n: number) => { setDir(n > step ? 1 : -1); setStep(n); setErr(null); haptic(); };

  const by = Number(f.birth_year);
  const aboutValid = f.display_name.trim() && by > 1900 && YEAR - by >= 18 && Number(f.height_cm) >= 100 && Number(f.weight_kg) >= 30 && f.sex;

  async function saveProfile(next: number) {
    setBusy(true);
    try {
      await api.updateProfile({
        display_name: f.display_name.trim(), birth_year: by, sex: f.sex as "male", height_cm: Number(f.height_cm),
        weight_kg: Number(f.weight_kg), activity_level: f.activity_level, diet: f.diet, allergies: f.allergies,
        dislikes: f.dislikes.split(",").map((s) => s.trim()).filter(Boolean), language_code: f.language_code,
      });
      if (next === 4) setTargets(await api.previewTargets(goal));
      go(next);
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }

  async function finish() {
    setBusy(true);
    try {
      if (targets) await api.setGoal(goal, { kcal: targets.kcal, protein_g: targets.protein_g, carbs_g: targets.carbs_g, fat_g: targets.fat_g, fiber_g: targets.fiber_g });
      await api.consent("meal_history", true);
      await api.updateProfile({ onboarded: true, language_code: f.language_code });
      refresh(); haptic(30); nav("/", { replace: true });
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }

  const morphMode = step === 4 ? "happy" : busy ? "thinking" : "idle";

  return (
    <div className="ob">
      <div className="ob__progress" aria-label={`Step ${step + 1} of ${TOTAL}`}><i style={{ width: `${((step + 1) / TOTAL) * 100}%` }} /></div>
      <div className="ob__body">
        <AnimatePresence mode="wait" custom={dir}>
          <motion.div key={step} custom={dir} className="stack" style={{ gap: 18 }}
            initial={{ opacity: 0, x: dir * 40 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: dir * -40 }} transition={{ type: "spring", stiffness: 260, damping: 28 }}>

            {step === 0 && (<div className="stack center" style={{ gap: 16, paddingTop: 20 }}>
              <img className="mascot" src="/brand/biteme-clay.png" alt="BiteMe mascot" />
              <h1>Hi, I'm BiteMe!</h1>
              <p className="muted" style={{ maxWidth: 360 }}>I learn how you eat and help you pick the right food — at restaurants and at home — in your language.</p>
              <div className="row wrap" style={{ justifyContent: "center" }}>{["📸 Read any menu", "🗣️ Talk in 11 languages", "🧠 Learns your habits"].map((t) => <span key={t} className="chip">{t}</span>)}</div>
            </div>)}

            {step === 1 && (<>
              <h1>About you</h1><p className="muted">This sets your daily targets. Only you can see it.</p>
              <div className="field"><label htmlFor="nm">What should I call you?</label><input id="nm" className="input" value={f.display_name} onChange={(e) => set("display_name", e.target.value)} placeholder="Your name" /></div>
              <div className="row"><div className="field" style={{ flex: 1 }}><label htmlFor="by">Birth year</label><input id="by" className="input" inputMode="numeric" value={f.birth_year} onChange={(e) => set("birth_year", e.target.value.replace(/\D/g, "").slice(0, 4))} placeholder="1995" /></div>
                <div className="field" style={{ flex: 1 }}><label>Sex</label><div className="row">{[["female", "F"], ["male", "M"], ["other", "Other"]].map(([v, l]) => <button key={v} className="chip" aria-pressed={f.sex === v} onClick={() => set("sex", v)}>{l}</button>)}</div></div></div>
              {by > 1900 && YEAR - by < 18 && <p className="notice">BiteMe.ai is for adults 18+.</p>}
              <div className="row"><div className="field" style={{ flex: 1 }}><label htmlFor="h">Height (cm)</label><input id="h" className="input" inputMode="decimal" value={f.height_cm} onChange={(e) => set("height_cm", e.target.value)} placeholder="165" /></div>
                <div className="field" style={{ flex: 1 }}><label htmlFor="w">Weight (kg)</label><input id="w" className="input" inputMode="decimal" value={f.weight_kg} onChange={(e) => set("weight_kg", e.target.value)} placeholder="65" /></div></div>
              <div className="field"><label>How active are you?</label><div className="row wrap">{ACTIVITY.map(([v, l]) => <button key={v} className="chip" aria-pressed={f.activity_level === v} onClick={() => set("activity_level", v)}>{l}</button>)}</div></div>
            </>)}

            {step === 2 && (<>
              <h1>How you eat</h1><p className="muted">I'll never recommend something that breaks these.</p>
              <div className="field"><label>Diet</label><div className="row wrap">{DIETS.map(([v, l]) => <button key={v} className="chip" aria-pressed={f.diet === v} onClick={() => set("diet", v)}>{l}</button>)}</div></div>
              <div className="field"><label>Allergies</label><div className="row wrap">{ALLERGIES.map((a) => {
                const on = f.allergies.includes(a);
                return <button key={a} className="chip" aria-pressed={on} onClick={() => set("allergies", on ? f.allergies.filter((x) => x !== a) : [...f.allergies, a])}>{a}</button>;
              })}</div></div>
              <div className="field"><label htmlFor="dl">Anything you dislike? (comma separated)</label><input id="dl" className="input" value={f.dislikes} onChange={(e) => set("dislikes", e.target.value)} placeholder="karela, mushroom" /></div>
            </>)}

            {step === 3 && (<>
              <h1>Your goal</h1><p className="muted">Pick one. You can change it anytime.</p>
              <div className="goal-grid">{GOALS.map((g) => (
                <button key={g.id} className="goal" aria-pressed={goal === g.id} onClick={() => { setGoal(g.id); haptic(); }} style={g.id === "maintain" ? { gridColumn: "span 2" } : undefined}>
                  <span className="emoji">{g.emoji}</span><b>{g.title}</b><span className="tiny muted">{g.sub}</span>
                </button>))}</div>
            </>)}

            {step === 4 && targets && (<div className="stack center" style={{ gap: 16 }}>
              <Morph mode={morphMode} size={170} />
              <h1>Your daily targets</h1>
              <p className="muted">Based on your body, activity and goal. Never below your resting energy ({targets.bmr} kcal).</p>
              <div className="target-tiles" style={{ width: "100%" }}>
                <div className="tile" style={{ gridColumn: "span 2" }}><b><Count to={targets.kcal} /></b><span>kcal per day</span></div>
                <div className="tile"><b><Count to={targets.protein_g} />g</b><span>Protein</span></div>
                <div className="tile"><b><Count to={targets.carbs_g} />g</b><span>Carbs</span></div>
                <div className="tile"><b><Count to={targets.fat_g} />g</b><span>Fat</span></div>
                <div className="tile"><b><Count to={targets.fiber_g} />g</b><span>Fibre</span></div>
              </div>
              <p className="tiny muted">Not medical advice. For medical conditions, follow your doctor's guidance.</p>
            </div>)}

            {step === 5 && (<>
              <h1>Talk & nudges</h1>
              <div className="field"><label>Which language should I speak?</label>
                <div className="row wrap">{LANGS.map((l) => <button key={l.code} className="chip" aria-pressed={f.language_code === l.code} onClick={() => set("language_code", l.code)}>{l.native}</button>)}</div>
                <p className="tiny muted">The app stays in English. I'll understand you in 22 Indian languages and reply in yours.</p></div>
              <div className="card stack">
                <h3>🔔 Meal check-ins</h3>
                <p className="muted small">About 2 hours after I suggest a meal, I'll ask what you actually ate. That's how I learn your habits.</p>
                {isIOS() && !isStandalone() && <p className="notice">On iPhone: tap Share → “Add to Home Screen”, open BiteMe.ai from there, then enable notifications.</p>}
                <button className="btn btn--soft" onClick={async () => setPushState(await enablePush().catch((e) => (e as Error).message))}>
                  {pushState === "granted" ? "✅ Notifications on" : "Enable notifications"}</button>
                {pushState && pushState !== "granted" && <p className="tiny muted">{({ denied: "Notifications were blocked in browser settings.", unsupported: "This browser doesn't support push.", "needs-install": "Add BiteMe.ai to your home screen first.", "no-key": "Push isn't configured yet (missing VAPID key)." } as Record<string, string>)[pushState] || pushState}</p>}
              </div>
            </>)}
          </motion.div>
        </AnimatePresence>
        {err && <p className="notice notice--err">{err}</p>}
      </div>
      <div className="ob__foot">
        {step > 0 && <button className="btn btn--ghost" onClick={() => go(step - 1)}>Back</button>}
        {step === 0 && <button className="btn btn--primary btn--block" onClick={() => go(1)}>Let's start</button>}
        {step === 1 && <button className="btn btn--primary btn--block" disabled={!aboutValid} onClick={() => go(2)}>Continue</button>}
        {step === 2 && <button className="btn btn--primary btn--block" onClick={() => go(3)}>Continue</button>}
        {step === 3 && <button className="btn btn--primary btn--block" disabled={busy} onClick={() => saveProfile(4)}>{busy ? "Calculating…" : "See my targets"}</button>}
        {step === 4 && <button className="btn btn--primary btn--block" onClick={() => go(5)}>Looks good</button>}
        {step === 5 && <button className="btn btn--primary btn--block" disabled={busy} onClick={finish}>{busy ? "Saving…" : "Start using BiteMe.ai"}</button>}
      </div>
    </div>
  );
}
