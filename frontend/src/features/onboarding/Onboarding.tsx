import { AnimatePresence, motion } from "framer-motion";
import { useEffect,useState } from "react";
import { Scene } from "../../design-system/Food";
import Mascot from "../../components/mascot/Mascot";
import { Brand, useToast } from "../../components/ui";
import { api } from "../../lib/api";
import { LANGUAGES } from "../../lib/config";
import { enablePush } from "../../lib/push";
import type { DietPref, GoalType } from "../../lib/types";

const GOALS: { v: GoalType; t: string; d: string }[] = [
  { v: "lose_weight", t: "Lose weight", d: "Gentle deficit, protein-first picks" },
  { v: "gain_muscle", t: "Build muscle", d: "Higher protein, enough fuel" },
  { v: "eat_balanced", t: "Eat balanced", d: "Better choices, no strict counting" },
  { v: "manage_diabetes", t: "Manage blood sugar", d: "Lower sugar & refined carbs" },
  { v: "heart_health", t: "Heart health", d: "Less salt and saturated fat" },
  { v: "maintain", t: "Maintain", d: "Stay where you are" },
];
const DIETS: { v: DietPref; t: string }[] = [
  { v: "veg", t: "Vegetarian" }, { v: "eggetarian", t: "Eggetarian" }, { v: "nonveg", t: "Non-veg" }, { v: "vegan", t: "Vegan" }, { v: "jain", t: "Jain" },
];
const ALLERGIES = ["peanut", "cashew", "gluten", "milk", "soy", "shellfish", "egg"];
const MIN_AGE = 18;
const maxBirthYear = () => new Date().getFullYear() - MIN_AGE;

export default function Onboarding({ userId,onDone }: { userId:string;onDone: () => void }) {
  const key="biteme:onboard:"+userId;
  const [draft]=useState(()=>{try{return JSON.parse(sessionStorage.getItem(key)||"null")}catch{return null}});
  const [step,setStep]=useState<number>(draft?.step??-1);
  const [f, setF] = useState(()=>({ display_name: "", cuisines:"", avoided:"", meal_times:{} as Record<string,string>, preferred_language: "en-IN", sex: "" as "" | "female" | "male" | "other", birth_year: "", height_cm: "",
    weight_kg: "", activity_level: "light", diet_pref: "veg" as DietPref, allergies: [] as string[], goal_type: "eat_balanced" as GoalType, ...(draft?.fields as Partial<{display_name:string}>||{}) }));
  useEffect(()=>{if(step<8)sessionStorage.setItem(key,JSON.stringify({step,fields:f}))},[step,f,key]);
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
        cuisines:f.cuisines.split(",").map(v=>v.trim()).filter(Boolean), avoided_foods:f.avoided.split(",").map(v=>v.trim()).filter(Boolean), meal_times:f.meal_times,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone, complete_onboarding: true });
      sessionStorage.removeItem(key);setStep(8);
    } catch (e) { toast((e as Error).message); } finally { setBusy(false); }
  };
  const steps = [
    <div key={0} className="stack">
      <h1>Get to know you</h1>
      <div className="field"><label htmlFor="n">What should I call you?</label><input id="n" className="input" value={f.display_name} onChange={(e) => up({ display_name: e.target.value })} placeholder="Your name" /></div>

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
    <div key={3} className="stack">
      <h2 style={{ fontSize: 26, fontWeight: 900 }}>Your goal</h2>
      {GOALS.map((g) => (
        <button key={g.v} className="goal-opt" aria-pressed={f.goal_type === g.v} onClick={() => up({ goal_type: g.v })}>
          <span className="stack" style={{ gap: 2 }}><b>{g.t}</b><span className="muted">{g.d}</span></span>
        </button>
      ))}
      <p className="muted">Not medical advice. If you have a condition, follow your clinician's plan.</p>
    </div>,
    <div key={2} className="stack">
      <h2 style={{ fontSize: 26, fontWeight: 900 }}>How do you eat?</h2>
      <div className="chips">{DIETS.map((d) => <button key={d.v} className="chip" aria-pressed={f.diet_pref === d.v} onClick={() => up({ diet_pref: d.v })}>{d.t}</button>)}</div>
      <label className="field">Cuisines you enjoy<input className="input" value={f.cuisines} onChange={e=>up({cuisines:e.target.value})} placeholder="e.g. Tamil, Punjabi"/></label>
    </div>,
    <div key="restrictions" className="stack"><h2>Anything to leave out?</h2><p className="sub">We filter known conflicts. Check ingredients with the kitchen if you have an allergy.</p>
      <label className="field">Foods you avoid<input className="input" value={f.avoided} onChange={e=>up({avoided:e.target.value})} placeholder="Separate names with commas"/></label>
      <b style={{ marginTop: 8 }}>Allergies</b>
      <div className="chips">{ALLERGIES.map((a) => <button key={a} className="chip" aria-pressed={f.allergies.includes(a)}
        onClick={() => up({ allergies: f.allergies.includes(a) ? f.allergies.filter((x) => x !== a) : [...f.allergies, a] })}>{a}</button>)}</div>
    </div>,
    <div key="routine" className="stack"><h2>Your usual meal times</h2><p className="sub">Set the times that matter to you, or leave them blank.</p><div className="grid2">{["breakfast","lunch","snack","dinner"].map(slot=><label key={slot} className="field">{slot[0].toUpperCase()+slot.slice(1)}<input className="input" type="time" value={f.meal_times[slot]||""} onChange={e=>{const times={...f.meal_times};if(e.target.value)times[slot]=e.target.value;else delete times[slot];up({meal_times:times})}}/></label>)}</div></div>,
    <div key="language" className="stack"><h2>How should we talk?</h2>      <div className="field"><label htmlFor="l">Voice language</label>
        <select id="l" className="input" value={f.preferred_language} onChange={(e) => up({ preferred_language: e.target.value })}>
          {LANGUAGES.filter((l) => l.code !== "auto").map((l) => <option key={l.code} value={l.code}>{l.label} · {l.native}</option>)}
        </select></div></div>,
    <div key="summary" className="stack"><h2>Here's what I know so far</h2><p className="sub">You can change these anytime in your profile.</p>{[[0,"Name",f.display_name||"Not set"],[2,"Goal",GOALS.find(g=>g.v===f.goal_type)?.t],[3,"Food preferences",DIETS.find(d=>d.v===f.diet_pref)?.t],[4,"Restrictions",[...f.allergies,f.avoided].filter(Boolean).join(", ")||"None specified"],[5,"Routine",Object.values(f.meal_times).join(" · ")||"Use typical meal times"],[6,"Voice",LANGUAGES.find(l=>l.code===f.preferred_language)?.label]].map(([n,label,value])=><div className="row between spread" key={label}><div><small>{label}</small><p>{value}</p></div><button className="text-link" onClick={()=>setStep(Number(n))}>Edit</button></div>)}</div>,
    <div key={4} className="stack" style={{ alignItems: "center", textAlign: "center" }}>
      <Mascot mode="happy" size={200} />
      <h2 style={{ fontSize: 26, fontWeight: 900 }}>Your profile is ready</h2>
      <p>{f.display_name} · {DIETS.find(d=>d.v===f.diet_pref)?.t} · {GOALS.find(g=>g.v===f.goal_type)?.t}</p><p className="sub">About 2 hours after a recommendation, I'll ask what you actually ate — that's how I learn your habits. Allow notifications so it reaches your lock screen.</p>
      <button className="btn btn-primary btn-block" onClick={async () => {
        try { const s = await enablePush(); if (s === "needs-install") toast("On iPhone: Share → Add to Home Screen, then enable in Me"); } catch (e) { toast((e as Error).message); }
        onDone();
      }}>Allow notifications</button>
      <button className="btn btn-ghost" onClick={onDone}>Maybe later</button>
    </div>,
  ];

  if(step===-1)return <main className="ob"><Brand/><section className="welcome stack"><Scene name="welcome"/><span className="eyebrow">Your food companion</span><h1>Eat well.<br/><span>Your way.</span></h1><p className="sub">Find your next meal, at the table or in your kitchen.</p></section><button className="btn btn-primary btn-block" onClick={()=>setStep(0)}>Get started</button></main>;
  return (
    <div className="ob">
      <div className="row between"><Brand />{step > 0 && step < 8 && <button className="btn btn-ghost" onClick={() => setStep(step - 1)}>Back</button>}</div>
      <div className="ob-progress">{Array.from({length:8},(_,i)=>i).map((i) => <i key={i} className={i <= step ? "on" : ""} />)}</div>
      <AnimatePresence mode="wait">
        <motion.div key={step} initial={{ opacity: 0, x: 30 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -30 }} transition={{ duration: 0.3 }}>{steps[step]}</motion.div>
      </AnimatePresence>
      {step < 8 && (
        <button className="btn btn-primary btn-block"  disabled={busy || (step === 1 && !!aboutError)} onClick={() => (step < 7 ? setStep(step + 1) : finish())}>
          {step < 7 ? "Continue" : busy ? "Setting up…" : "Save my profile"}
        </button>
      )}
    </div>
  );
}
