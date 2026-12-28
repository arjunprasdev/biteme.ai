import { useJourney } from "../../lib/journey";
import { english } from "../../i18n/en";
import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useState } from "react";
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
  { v: "veg", t: "Vegetarian" },
  { v: "eggetarian", t: "Eggetarian" },
  { v: "nonveg", t: "Non-veg" },
  { v: "vegan", t: "Vegan" },
  { v: "jain", t: "Jain" },
];
const ALLERGIES = ["peanut", "cashew", "gluten", "milk", "soy", "shellfish", "egg"];
const MIN_AGE = 18;
const maxBirthYear = () => new Date().getFullYear() - MIN_AGE;

export default function Onboarding({ userId, onDone }: { userId: string; onDone: () => void }) {
  const key = "biteme:onboard:" + userId;
  const [draft] = useState(() => {
    try {
      return JSON.parse(sessionStorage.getItem(key) || "null");
    } catch {
      return null;
    }
  });
  const [step, setStep] = useJourney<number>("onboardingStep", draft?.step ?? -1, true);
  const [f, setF] = useState(() => ({
    display_name: "",
    consent: false,
    cuisines: "",
    avoided: "",
    meal_times: {} as Record<string, string>,
    preferred_language: "en-IN",
    sex: "" as "" | "female" | "male" | "other",
    birth_year: "",
    height_cm: "",
    weight_kg: "",
    activity_level: "light",
    diet_pref: "veg" as DietPref,
    allergies: [] as string[],
    goal_type: "eat_balanced" as GoalType,
    ...((draft?.fields as Partial<{ display_name: string }>) || {}),
  }));
  useEffect(() => {
    if (step < 8) sessionStorage.setItem(key, JSON.stringify({ step, fields: f }));
  }, [step, f, key]);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const up = (p: Partial<typeof f>) => setF((x) => ({ ...x, ...p }));
  const by = f.birth_year.length === 4 ? +f.birth_year : null;
  const aboutError =
    f.birth_year && (by === null || by < 1920)
      ? "Enter a 4-digit birth year."
      : by !== null && by > maxBirthYear()
        ? `BiteMe.ai is for adults (${MIN_AGE}+).`
        : f.height_cm && !(+f.height_cm >= 90 && +f.height_cm <= 250)
          ? "Height should be between 90 and 250 cm."
          : f.weight_kg && !(+f.weight_kg >= 25 && +f.weight_kg <= 300)
            ? "Weight should be between 25 and 300 kg."
            : null;

  const finish = async () => {
    setBusy(true);
    try {
      await api.putProfile({
        display_name: f.display_name || null,
        preferred_language: f.preferred_language,
        sex: f.sex || null,
        birth_year: f.birth_year ? +f.birth_year : null,
        height_cm: f.height_cm ? +f.height_cm : null,
        weight_kg: f.weight_kg ? +f.weight_kg : null,
        activity_level: f.activity_level,
        diet_pref: f.diet_pref,
        allergies: f.allergies,
        goal_type: f.goal_type,
        cuisines: f.cuisines
          .split(",")
          .map((v) => v.trim())
          .filter(Boolean),
        avoided_foods: f.avoided
          .split(",")
          .map((v) => v.trim())
          .filter(Boolean),
        meal_times: f.meal_times,
        history_consent: f.consent,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
        complete_onboarding: true,
      });
      sessionStorage.removeItem(key);
      setStep(8);
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const steps = [
    <div key={0} className="stack">
      <h1>{copy.getToKnowYou}</h1>
      <div className="field">
        <label htmlFor="n">{copy.whatShouldICallYou}</label>
        <input
          id="n"
          className="input"
          value={f.display_name}
          onChange={(e) => up({ display_name: e.target.value })}
          placeholder={copy.yourName}
        />
      </div>
    </div>,
    <div key={1} className="stack">
      <h2 style={{ fontSize: 26, fontWeight: 900 }}>{copy.aboutYou}</h2>
      <p className="sub">{copy.usedOnlyToEstimateYourDaily}</p>
      <div className="chips">
        {(["female", "male", "other"] as const).map((s) => (
          <button key={s} className="chip" aria-pressed={f.sex === s} onClick={() => up({ sex: s })}>
            {s[0].toUpperCase() + s.slice(1)}
          </button>
        ))}
      </div>
      <div className="grid2">
        <div className="field">
          <label htmlFor="birth-year">{copy.birthYear}</label>
          <input
            id="birth-year"
            className="input"
            inputMode="numeric"
            value={f.birth_year}
            onChange={(e) => up({ birth_year: e.target.value.replace(/\D/g, "").slice(0, 4) })}
            placeholder="1996"
          />
        </div>
        <div className="field">
          <label htmlFor="height">{copy.heightCm}</label>
          <input
            id="height"
            className="input"
            inputMode="decimal"
            value={f.height_cm}
            onChange={(e) => up({ height_cm: e.target.value })}
            placeholder="165"
          />
        </div>
        <div className="field">
          <label htmlFor="weight">{copy.weightKg}</label>
          <input
            id="weight"
            className="input"
            inputMode="decimal"
            value={f.weight_kg}
            onChange={(e) => up({ weight_kg: e.target.value })}
            placeholder="62"
          />
        </div>
        <div className="field">
          <label htmlFor="activity">{copy.activity}</label>
          <select
            id="activity"
            className="input"
            value={f.activity_level}
            onChange={(e) => up({ activity_level: e.target.value })}
          >
            <option value="sedentary">{copy.mostlySitting}</option>
            <option value="light">{copy.light}</option>
            <option value="moderate">{copy.moderate}</option>
            <option value="active">{copy.veryActive}</option>
          </select>
        </div>
      </div>
      {aboutError && (
        <p className="sub" role="alert" style={{ color: "var(--clay)" }}>
          {aboutError}
        </p>
      )}
    </div>,
    <div key={3} className="stack">
      <h2 style={{ fontSize: 26, fontWeight: 900 }}>{copy.yourGoal}</h2>
      {GOALS.map((g) => (
        <button
          key={g.v}
          className="goal-opt"
          aria-pressed={f.goal_type === g.v}
          onClick={() => up({ goal_type: g.v })}
        >
          <span className="stack" style={{ gap: 2 }}>
            <b>{g.t}</b>
            <span className="muted">{g.d}</span>
          </span>
        </button>
      ))}
      <p className="muted">{copy.notMedicalAdviceIfYouHave}</p>
    </div>,
    <div key={2} className="stack">
      <h2 style={{ fontSize: 26, fontWeight: 900 }}>{copy.howDoYouEat}</h2>
      <div className="chips">
        {DIETS.map((d) => (
          <button
            key={d.v}
            className="chip"
            aria-pressed={f.diet_pref === d.v}
            onClick={() => up({ diet_pref: d.v })}
          >
            {d.t}
          </button>
        ))}
      </div>
      <label className="field">
        {copy.cuisinesYouEnjoy}
        <input
          className="input"
          value={f.cuisines}
          onChange={(e) => up({ cuisines: e.target.value })}
          placeholder={copy.eGTamilPunjabi}
        />
      </label>
    </div>,
    <div key="restrictions" className="stack">
      <h2>{copy.anythingToLeaveOut}</h2>
      <p className="sub">{copy.weFilterKnownConflictsCheckIngredients}</p>
      <label className="field">
        {copy.foodsYouAvoid}
        <input
          className="input"
          value={f.avoided}
          onChange={(e) => up({ avoided: e.target.value })}
          placeholder={copy.separateNamesWithCommas}
        />
      </label>
      <b style={{ marginTop: 8 }}>{copy.allergies}</b>
      <div className="chips">
        {ALLERGIES.map((a) => (
          <button
            key={a}
            className="chip"
            aria-pressed={f.allergies.includes(a)}
            onClick={() =>
              up({
                allergies: f.allergies.includes(a) ? f.allergies.filter((x) => x !== a) : [...f.allergies, a],
              })
            }
          >
            {a}
          </button>
        ))}
      </div>
    </div>,
    <div key="routine" className="stack">
      <h2>{copy.yourUsualMealTimes}</h2>
      <p className="sub">{copy.setTheTimesThatMatterTo}</p>
      <div className="grid2">
        {["breakfast", "lunch", "snack", "dinner"].map((slot) => (
          <label key={slot} className="field">
            {slot[0].toUpperCase() + slot.slice(1)}
            <input
              className="input"
              type="time"
              value={f.meal_times[slot] || ""}
              onChange={(e) => {
                const times = { ...f.meal_times };
                if (e.target.value) times[slot] = e.target.value;
                else delete times[slot];
                up({ meal_times: times });
              }}
            />
          </label>
        ))}
      </div>
    </div>,
    <div key="language" className="stack">
      <h2>{copy.howShouldWeTalk}</h2>{" "}
      <div className="field">
        <label htmlFor="l">{copy.voiceLanguage}</label>
        <select
          id="l"
          className="input"
          value={f.preferred_language}
          onChange={(e) => up({ preferred_language: e.target.value })}
        >
          {LANGUAGES.filter((l) => l.code !== "auto").map((l) => (
            <option key={l.code} value={l.code}>
              {l.label} · {l.native}
            </option>
          ))}
        </select>
      </div>
    </div>,
    <div key="summary" className="stack">
      <h2>{copy.hereSWhatIKnowSo}</h2>
      <p className="sub">{copy.youCanChangeTheseAnytimeIn}</p>
      {[
        [0, "Name", f.display_name || "Not set"],
        [2, "Goal", GOALS.find((g) => g.v === f.goal_type)?.t],
        [3, "Food preferences", DIETS.find((d) => d.v === f.diet_pref)?.t],
        [4, "Restrictions", [...f.allergies, f.avoided].filter(Boolean).join(", ") || "None specified"],
        [5, "Routine", Object.values(f.meal_times).join(" · ") || "Use typical meal times"],
        [6, "Voice", LANGUAGES.find((l) => l.code === f.preferred_language)?.label],
      ].map(([n, label, value]) => (
        <div className="row between spread" key={label}>
          <div>
            <small>{label}</small>
            <p>{value}</p>
          </div>
          <button className="text-link" onClick={() => setStep(Number(n))}>
            {copy.edit}
          </button>
        </div>
      ))}
    </div>,
    <div key={4} className="stack" style={{ alignItems: "center", textAlign: "center" }}>
      <Mascot mode="happy" size={200} />
      <h2 style={{ fontSize: 26, fontWeight: 900 }}>{copy.yourProfileIsReady}</h2>
      <p>
        {f.display_name} · {DIETS.find((d) => d.v === f.diet_pref)?.t} ·{" "}
        {GOALS.find((g) => g.v === f.goal_type)?.t}
      </p>
      <p className="sub">{copy.about2HoursAfterARecommendation}</p>
      <button
        className="btn btn-primary btn-block"
        onClick={async () => {
          try {
            const s = await enablePush();
            if (s === "needs-install") toast(copy.onIphoneShareAddToHome);
          } catch (e) {
            toast((e as Error).message);
          }
          onDone();
        }}
      >
        {copy.allowNotifications}
      </button>
      <button className="btn btn-ghost" onClick={onDone}>
        {copy.maybeLater}
      </button>
    </div>,
  ];

  if (step === -1)
    return (
      <main className="ob">
        <Brand />
        <section className="welcome stack">
          <Scene name="welcome" />
          <span className="eyebrow">{copy.yourFoodCompanion}</span>
          <h1>
            {copy.eatWell}
            <br />
            <span>{copy.yourWay}</span>
          </h1>
          <p className="sub">{copy.findYourNextMealAtThe}</p>
        </section>
        <button className="btn btn-primary btn-block" onClick={() => setStep(0)}>
          {copy.getStarted}
        </button>
      </main>
    );
  return (
    <div className="ob">
      <div className="row between">
        <Brand />
        {step > 0 && step < 8 && (
          <button
            className="btn btn-ghost"
            onClick={() =>
              window.history.state?.usr?.opened === "onboardingStep"
                ? window.history.back()
                : setStep(step - 1, false)
            }
          >
            {copy.back}
          </button>
        )}
      </div>
      <div className="ob-progress">
        {Array.from({ length: 8 }, (_, i) => i).map((i) => (
          <i key={i} className={i <= step ? "on" : ""} />
        ))}
      </div>
      <AnimatePresence mode="wait">
        <motion.div
          key={step}
          initial={{ opacity: 0, x: 30 }}
          animate={{ opacity: 1, x: 0 }}
          exit={{ opacity: 0, x: -30 }}
          transition={{ duration: 0.3 }}
        >
          {steps[step]}
        </motion.div>
      </AnimatePresence>
      {step === 7 && (
        <label className="row">
          <input type="checkbox" checked={f.consent} onChange={(e) => up({ consent: e.target.checked })} />
          I’m 18 or older and agree to store my confirmed meals for personalised suggestions.
        </label>
      )}
      {step < 8 && (
        <button
          className="btn btn-primary btn-block"
          disabled={busy || (step === 7 && !f.consent) || (step === 1 && !!aboutError)}
          onClick={() => (step < 7 ? setStep(step + 1) : finish())}
        >
          {step < 7 ? copy.continue : busy ? copy.settingUp : copy.saveMyProfile}
        </button>
      )}
    </div>
  );
}

const copy = english.Onboarding;
