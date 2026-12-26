import { AnimatePresence, motion } from "framer-motion";
import { useState } from "react";
import Mascot from "../../components/mascot/Mascot";
import { Brand, useToast } from "../../components/ui";
import { api } from "../../lib/api";
import { LANGUAGES } from "../../lib/config";
import { enablePush } from "../../lib/push";
import type { DietPref, GoalType } from "../../lib/types";

const GOALS: { v: GoalType; e: string; t: string; d: string }[] = [
  { v: "lose_weight", e: "🔥", t: "Lose weight", d: "Gentle deficit, protein-first picks" },
  { v: "gain_muscle", e: "💪", t: "Build muscle", d: "Higher protein, enough fuel" },
  { v: "eat_balanced", e: "🥗", t: "Eat balanced", d: "Better choices, no strict counting" },
  { v: "manage_diabetes", e: "🩸", t: "Manage blood sugar", d: "Lower sugar & refined carbs" },
  { v: "heart_health", e: "❤️", t: "Heart health", d: "Less salt and saturated fat" },
  { v: "maintain", e: "⚖️", t: "Maintain", d: "Stay where you are" },
];
const DIETS: { v: DietPref; t: string }[] = [
  { v: "veg", t: "🥦 Vegetarian" }, { v: "eggetarian", t: "🥚 Eggetarian" }, { v: "nonveg", t: "🍗 Non-veg" }, { v: "vegan", t: "🌱 Vegan" }, { v: "jain", t: "🙏 Jain" },
];
const ALLERGIES = ["peanut", "cashew", "gluten", "milk", "soy", "shellfish", "egg"];
const MIN_AGE = 18;
const maxBirthYear = () => new Date().getFullYear() - MIN_AGE;

export default function Onboarding({ onDone }: { onDone: () => void }) {
  const [step, setStep] = useState(0);
  const [f, setF] = useState({ display_name: "", preferred_language: "en-IN", sex: "" as "" | "female" | "male" | "other", birth_year: "", height_cm: "",
    weight_kg: "", activity_level: "light", diet_pref: "veg" as DietPref, allergies: [] as string[], goal_type: "eat_balanced" as GoalType });
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const up = (p: Partial<typeof f>) => setF((x) => ({ ...x, ...p }));
  const by = f.birth_year.length === 4 ? +f.birth_year : null;
  const aboutError = f.birth_year && (by === null || by < 1920) ? "Enter a 4-digit birth year."
    : by !== null && by > maxBirthYear() ? `BiteMe.ai is for adults (${MIN_AGE}+).`
    : f.height_cm && !(+f.height_cm >= 90 && +f.height_cm <= 250) ? "Height should be between 90 and 250 cm."
    : f.weight_kg && !(+f.weight_kg >= 25 && +f.weight_kg <= 300) ? "Weight should be between 25 and 300 kg." : null;

  const finish = async () => {
    setBusy(true);
    try {
      await api.putProfile({ display_name: f.display_name || null, preferred_language: f.preferred_language, sex: f.sex || null,
        birth_year: f.birth_year ? +f.birth_year : null, height_cm: f.height_cm ? +f.height_cm : null, weight_kg: f.weight_kg ? +f.weight_kg : null,
        activity_level: f.activity_level, diet_pref: f.diet_pref, allergies: f.allergies, goal_type: f.goal_type,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone, complete_onboarding: true });
      setStep(4);
    } catch (e) { toast((e as Error).message); } finally { setBusy(false); }
  };
  const steps = [
    <div key={0} className="stack">
      <div style={{ display: "grid", placeItems: "center" }}><Mascot mode="happy" size={200} /></div>
      <h1 style={{ fontSize: 30, fontWeight: 900 }}>Hi, I'm BiteMe 👋</h1>
      <p className="sub">I help you pick what to eat — at restaurants and at home — based on your goal and what you've already eaten today.</p>
      <div className="field"><label htmlFor="n">What should I call you?</label><input id="n" className="input" value={f.display_name} onChange={(e) => up({ display_name: e.target.value })} placeholder="Your name" /></div>
      <div className="field"><label htmlFor="l">Voice language</label>
        <select id="l" className="input" value={f.preferred_language} onChange={(e) => up({ preferred_language: e.target.value })}>
          {LANGUAGES.filter((l) => l.code !== "auto").map((l) => <option key={l.code} value={l.code}>{l.label} · {l.native}</option>)}
        </select></div>
    </div>,
    <div key={1} className="stack">
      <h2 style={{ fontSize: 26, fontWeight: 900 }}>About you</h2>
      <p className="sub">Used only to estimate your daily needs. Skip anything you like.</p>
      <div className="chips">{(["female", "male", "other"] as const).map((s) => <button key={s} className="chip" aria-pressed={f.sex === s} onClick={() => up({ sex: s })}>{s[0].toUpperCase() + s.slice(1)}</button>)}</div>
      <div className="grid2">
        <div className="field"><label>Birth year</label><input className="input" inputMode="numeric" value={f.birth_year} onChange={(e) => up({ birth_year: e.target.value.replace(/\D/g, "").slice(0, 4) })} placeholder="1996" /></div>
        <div className="field"><label>Height (cm)</label><input className="input" inputMode="decimal" value={f.height_cm} onChange={(e) => up({ height_cm: e.target.value })} placeholder="165" /></div>
        <div className="field"><label>Weight (kg)</label><input className="input" inputMode="decimal" value={f.weight_kg} onChange={(e) => up({ weight_kg: e.target.value })} placeholder="62" /></div>
        <div className="field"><label>Activity</label><select className="input" value={f.activity_level} onChange={(e) => up({ activity_level: e.target.value })}>
          <option value="sedentary">Mostly sitting</option><option value="light">Light</option><option value="moderate">Moderate</option><option value="active">Very active</option></select></div>
      </div>
      {aboutError && <p className="sub" role="alert" style={{ color: "var(--clay)" }}>{aboutError}</p>}
    </div>,
    <div key={2} className="stack">
      <h2 style={{ fontSize: 26, fontWeight: 900 }}>How do you eat?</h2>
      <div className="chips">{DIETS.map((d) => <button key={d.v} className="chip" aria-pressed={f.diet_pref === d.v} onClick={() => up({ diet_pref: d.v })}>{d.t}</button>)}</div>
      <b style={{ marginTop: 8 }}>Allergies (we'll never suggest these)</b>
      <div className="chips">{ALLERGIES.map((a) => <button key={a} className="chip" aria-pressed={f.allergies.includes(a)}
        onClick={() => up({ allergies: f.allergies.includes(a) ? f.allergies.filter((x) => x !== a) : [...f.allergies, a] })}>{a}</button>)}</div>
    </div>,
    <div key={3} className="stack">
      <h2 style={{ fontSize: 26, fontWeight: 900 }}>Your goal</h2>
      {GOALS.map((g) => (
        <button key={g.v} className="goal-opt" aria-pressed={f.goal_type === g.v} onClick={() => up({ goal_type: g.v })}>
          <span className="e">{g.e}</span><span className="stack" style={{ gap: 2 }}><b>{g.t}</b><span className="muted">{g.d}</span></span>
        </button>
      ))}
      <p className="muted">Not medical advice. If you have a condition, follow your clinician's plan.</p>
    </div>,
    <div key={4} className="stack" style={{ alignItems: "center", textAlign: "center" }}>
      <Mascot mode="happy" size={200} />
      <h2 style={{ fontSize: 26, fontWeight: 900 }}>One last thing</h2>
      <p className="sub">About 2 hours after a recommendation, I'll ask what you actually ate — that's how I learn your habits. Allow notifications so it reaches your lock screen.</p>
      <button className="btn btn-primary btn-block" onClick={async () => {
        try { const s = await enablePush(); if (s === "needs-install") toast("On iPhone: Share → Add to Home Screen, then enable in Me"); } catch (e) { toast((e as Error).message); }
        onDone();
      }}>🔔 Allow notifications</button>
      <button className="btn btn-ghost" onClick={onDone}>Maybe later</button>
    </div>,
  ];

  return (
    <div className="ob">
      <div className="row between"><Brand />{step > 0 && step < 4 && <button className="btn btn-ghost" onClick={() => setStep(step - 1)}>Back</button>}</div>
      <div className="ob-progress">{[0, 1, 2, 3].map((i) => <i key={i} className={i <= step ? "on" : ""} />)}</div>
      <AnimatePresence mode="wait">
        <motion.div key={step} initial={{ opacity: 0, x: 30 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -30 }} transition={{ duration: 0.3 }}>{steps[step]}</motion.div>
      </AnimatePresence>
      {step < 4 && (
        <button className="btn btn-primary btn-block" style={{ marginTop: "auto" }} disabled={busy || (step === 1 && !!aboutError)} onClick={() => (step < 3 ? setStep(step + 1) : finish())}>
          {step < 3 ? "Continue" : busy ? "Setting up…" : "Start eating smarter"}
        </button>
      )}
    </div>
  );
}
