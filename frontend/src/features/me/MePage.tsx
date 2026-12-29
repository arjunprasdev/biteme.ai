import { english } from "../../i18n/en";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { useEffect, useState } from "react";
import { stagger, useToast } from "../../components/ui";
import { api } from "../../lib/api";
import { LANGUAGES } from "../../lib/config";
import { GOAL_LABEL } from "../../lib/format";
import { disablePush, enablePush, pushState, subscriptionState } from "../../lib/push";
import { supabase } from "../../lib/supabase";
import type { GoalType } from "../../lib/types";

export default function MePage() {
  const qc = useQueryClient();
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });
  const habits = useQuery({ queryKey: ["habits"], queryFn: api.habits });
  const [push, setPush] = useState(pushState());
  const toast = useToast();
  useEffect(() => {
    void subscriptionState()
      .then(setPush)
      .catch(() => {});
  }, []);
  const p = me.data?.profile;
  const goal = me.data?.goal;
  const save = async (b: Record<string, unknown>) => {
    try {
      qc.setQueryData(["me"], await api.putProfile(b));
      qc.invalidateQueries({ queryKey: ["today"] });
      toast(copy.saved);
    } catch (e) {
      toast((e as Error).message);
    }
  };
  if (!p) return null;
  const s = habits.data?.stats ?? {};
  const stat = (k: string) => (s[k] == null ? "–" : String(s[k]));

  return (
    <div className="stack" style={{ gap: 16 }}>
      <h1 className="page-title">{copy.myProfile}</h1>
      <section className="card stack">
        <label className="field">
          {copy.name}
          <input
            className="input"
            defaultValue={p.display_name || ""}
            onBlur={(e) => {
              if (e.target.value !== p.display_name) void save({ display_name: e.target.value });
            }}
          />
        </label>
        <label className="field">
          {copy.foodPreference}
          <select className="input" value={p.diet_pref} onChange={(e) => save({ diet_pref: e.target.value })}>
            {Object.entries({
              veg: "Vegetarian",
              nonveg: "Non-vegetarian",
              eggetarian: "Eggetarian",
              vegan: "Vegan",
              jain: "Jain",
            }).map(([v, t]) => (
              <option key={v} value={v}>
                {t}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          {copy.allergiesCommaSeparated}
          <input
            className="input"
            defaultValue={p.allergies.join(", ")}
            onBlur={(e) =>
              save({
                allergies: e.target.value
                  .split(",")
                  .map((a) => a.trim())
                  .filter(Boolean),
              })
            }
          />
        </label>
        <label className="field">
          {copy.foodsYouAvoid}
          <input
            className="input"
            defaultValue={p.avoided_foods?.join(", ")}
            onBlur={(e) =>
              save({
                avoided_foods: e.target.value
                  .split(",")
                  .map((v) => v.trim())
                  .filter(Boolean),
              })
            }
          />
        </label>
        <label className="field">
          {copy.cuisinesYouEnjoy}
          <input
            className="input"
            defaultValue={p.cuisines?.join(", ")}
            onBlur={(e) =>
              save({
                cuisines: e.target.value
                  .split(",")
                  .map((v) => v.trim())
                  .filter(Boolean),
              })
            }
          />
        </label>
        <details>
          <summary>{copy.mealTimings}</summary>
          <div className="grid2">
            {(["breakfast", "lunch", "snack", "dinner"] as const).map((slot) => (
              <label className="field" key={slot}>
                {slot}
                <input
                  className="input"
                  type="time"
                  defaultValue={p.meal_times?.[slot]}
                  onBlur={(e) => {
                    const times = { ...p.meal_times };
                    if (e.target.value) times[slot] = e.target.value;
                    else delete times[slot];
                    save({ meal_times: times });
                  }}
                />
              </label>
            ))}
          </div>
        </details>
      </section>
      <motion.div className="card stack" {...stagger(0)}>
        <b>{copy.goal}</b>
        <div className="chips">
          {(Object.keys(GOAL_LABEL) as GoalType[]).map((g) => (
            <button
              key={g}
              className="chip"
              aria-pressed={goal?.type === g}
              onClick={() => save({ goal_type: g })}
            >
              {GOAL_LABEL[g]}
            </button>
          ))}
        </div>
        {goal && (
          <details>
            <summary>{copy.adjustNutritionTargets}</summary>
            <form
              key={goal.id}
              className="stack"
              onSubmit={async (e) => {
                e.preventDefault();
                const values = Object.fromEntries(
                  Array.from(new FormData(e.currentTarget), ([key, v]) => [key, Number(v)]),
                );
                try {
                  await api.targets(values);
                  await Promise.all(
                    ["me", "today", "next"].map((key) => qc.invalidateQueries({ queryKey: [key] })),
                  );
                  toast(copy.targetsUpdated);
                } catch (err) {
                  toast((err as Error).message);
                }
              }}
            >
              {(
                [
                  ["kcal", "Energy (kcal)"],
                  ["protein_g", "Protein (g)"],
                  ["carbs_g", "Carbs (g)"],
                  ["fat_g", "Fat (g)"],
                  ["fibre_g", "Fibre (g)"],
                ] as const
              ).map(([key, label]) => (
                <label key={key} className="field">
                  {label}
                  <input
                    required
                    className="input"
                    name={key}
                    type="number"
                    min="0.1"
                    step="any"
                    defaultValue={goal.targets[key]}
                  />
                </label>
              ))}
              <button className="btn btn-primary">{copy.saveTargets}</button>
            </form>
          </details>
        )}
        {goal && (
          <p className="muted">
            {copy.dailyTarget}
            {goal.targets.kcal}
            {copy.kcalProtein}
            {goal.targets.protein_g}
            {copy.gCarbs}
            {goal.targets.carbs_g}
            {copy.gFat}
            {goal.targets.fat_g}
            {copy.g}
          </p>
        )}
      </motion.div>
      <motion.div className="card stack" {...stagger(1)}>
        <b>{copy.voiceLanguage}</b>
        <select
          className="input"
          value={p.preferred_language}
          onChange={(e) => save({ preferred_language: e.target.value })}
        >
          {LANGUAGES.filter((l) => l.code !== "auto").map((l) => (
            <option key={l.code} value={l.code}>
              {l.label} · {l.native}
            </option>
          ))}
        </select>
        <b>{copy.quietHoursNoFollowUps}</b>
        <div className="grid2">
          <input
            className="input"
            type="time"
            defaultValue={p.quiet_start}
            onBlur={(e) => save({ quiet_start: e.target.value })}
            aria-label={copy.quietFrom}
          />
          <input
            className="input"
            type="time"
            defaultValue={p.quiet_end}
            onBlur={(e) => save({ quiet_end: e.target.value })}
            aria-label={copy.quietUntil}
          />
        </div>
      </motion.div>
      <motion.div className="card stack" {...stagger(2)}>
        <div className="row between">
          <b>{copy.mealFollowUps}</b>
          <span className="pill">
            {push === "granted"
              ? copy.on
              : push === "denied"
                ? copy.blocked
                : push === "needs-install"
                  ? copy.installApp
                  : push === "unsupported"
                    ? copy.unsupported
                    : copy.off}
          </span>
        </div>
        {push === "needs-install" && <p className="sub">{copy.onIphoneTapShareAddTo}</p>}
        {push === "denied" && <p className="sub">{copy.notificationsAreBlockedInBrowserSettings}</p>}
        {push === "default" && (
          <button
            className="btn btn-primary"
            onClick={async () => {
              try {
                setPush(await enablePush());
              } catch (e) {
                toast((e as Error).message);
              }
            }}
          >
            {copy.enableNotifications}
          </button>
        )}
        {push === "granted" && (
          <button
            className="btn btn-soft"
            onClick={async () => {
              try {
                setPush(await disablePush());
              } catch (e) {
                toast((e as Error).message);
              }
            }}
          >
            Turn off notifications on this device
          </button>
        )}
        {push === "granted" && import.meta.env.DEV && (
          <div className="grid2">
            <button
              className="btn btn-soft"
              onClick={async () => {
                try {
                  const r = await api.pushTest();
                  toast(r.sent ? copy.sentCheckYourNotificationBanner : (r.errors[0] ?? copy.notSent));
                } catch (e) {
                  toast((e as Error).message);
                }
              }}
            >
              {copy.testPush}
            </button>
            <button
              className="btn btn-soft"
              onClick={async () => {
                try {
                  await api.testFollowup();
                  toast(copy.followUpArrivesIn2050);
                } catch (e) {
                  toast((e as Error).message);
                }
              }}
            >
              {copy.testFollowUp}
            </button>
          </div>
        )}
      </motion.div>
      <motion.div className="card stack" {...stagger(3)}>
        <b>{copy.whatBitemeAiHasLearned}</b>
        <div className="grid2 sub">
          <span>
            {copy.daysLogged28d}
            <b>{stat("days_logged_28")}</b>
          </span>
          <span>
            {copy.streak}
            <b>{stat("streak_days")}</b>
          </span>
          <span>
            {copy.avgKcal7d}
            <b>{stat("avg_kcal_7")}</b>
          </span>
          <span>
            {copy.avgProtein7d}
            <b>{stat("avg_protein_7")}</b>
          </span>
          <span>
            {copy.eatingOut}
            <b>{s.eat_out_share_7 != null ? `${Math.round(+(s.eat_out_share_7 as number) * 100)}%` : "–"}</b>
          </span>
          <span>
            {copy.friedShare}
            <b>{s.fried_share_7 != null ? `${Math.round(+(s.fried_share_7 as number) * 100)}%` : "–"}</b>
          </span>
        </div>
        <p className="muted">
          {copy.profileConfidence}
          {stat("confidence")}
          {copy.insightsOnlyShapeRecommendationsAfter3}
        </p>
      </motion.div>
      <details className="spread">
        <summary>{copy.aboutYourNutritionData}</summary>
        <p>{copy.indbReferencesAreMatchedRecipesFrom}</p>
      </details>
      <details className="spread">
        <summary>{copy.privacyAndData}</summary>
        <p>{copy.yourProfileAndConfirmedMealsPersonalise}</p>
      </details>
      {!import.meta.env.DEV || supabase ? (
        <button className="btn btn-soft" onClick={() => void supabase?.auth.signOut()}>
          Sign out
        </button>
      ) : null}
    </div>
  );
}

const copy = english.MePage;
