import { english } from "../../i18n/en";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../lib/api";
import { ProgressRing, useToast } from "../../components/ui";
import LogSheet from "../today/LogSheet";
import type { Meal, Slot, Targets } from "../../lib/types";

type NutrientKey = "protein_g" | "fat_g" | "carbs_g" | "fibre_g" | "sodium_mg";
const nutrientCards: { key: NutrientKey; label: string; color: string; unit: string }[] = [
  { key: "protein_g", label: "Protein", color: "var(--best)", unit: "g" },
  { key: "fat_g", label: "Fats", color: "var(--better)", unit: "g" },
  { key: "carbs_g", label: "Carbs", color: "var(--peach)", unit: "g" },
  { key: "fibre_g", label: "Fibre", color: "var(--verified)", unit: "g" },
  { key: "sodium_mg", label: "Micronutrients", color: "var(--clay)", unit: "mg" },
];
const slots: { slot: Slot; label: string }[] = [
  { slot: "breakfast", label: "Breakfast" }, { slot: "lunch", label: "Lunch" }, { slot: "dinner", label: "Dinner" },
];
const totalFor = (meals: Meal[], key: NutrientKey) => meals.reduce((total, meal) => total + meal.items.reduce((sum, item) => sum + Number(item.nutrition[key] || 0), 0), 0);
function preferredMeal(meals: Meal[], slot: Slot) {
  const counts = new Map<string, number>();
  meals.filter((meal) => meal.slot === slot).forEach((meal) => meal.items.forEach((item) => {
    const name = item.name.trim(); if (name) counts.set(name, (counts.get(name) || 0) + 1);
  }));
  return [...counts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] || "No pattern yet";
}
function confidenceLabel(value: unknown) { return value === "established" ? "High" : value === "warming" ? "Medium" : "Low"; }
function confidenceClass(value: unknown) { return value === "established" ? "confidence-high" : value === "warming" ? "confidence-medium" : "confidence-low"; }
function WeeklyMetric({ label, value, warning, times = false, percent = false }: { label: string; value: number; warning: boolean; times?: boolean; percent?: boolean }) {
  return <div className={`habit-weekly-metric ${warning ? "metric-warning" : "metric-good"}`}><strong>{times ? `${value.toFixed(1)} times` : percent ? `${Math.round(value * 100)}%` : value.toFixed(1)}</strong><span>{label}</span><small>{warning ? "Needs attention" : "Looking good"}</small></div>;
}

export default function HabitsPageRedesigned() {
  const habits = useQuery({ queryKey: ["habits"], queryFn: api.habits });
  const meals = useQuery({ queryKey: ["timeline"], queryFn: () => api.meals(3650) });
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });
  const [logOpen, setLogOpen] = useState(false);
  const qc = useQueryClient(); const toast = useToast(); const stats = habits.data?.stats || {};
  const allMeals = meals.data || []; const loggedDays = Number(stats.days_logged_total ?? stats.days_logged_28 ?? 0);
  const targets: Targets = me.data?.goal?.targets || { kcal: 2000, protein_g: 60, carbs_g: 250, fat_g: 65, fibre_g: 30, sugar_g: 25, sodium_mg: 2000 };
  const completedDays = useMemo(() => new Set(allMeals.map((meal) => meal.local_date || meal.eaten_at.slice(0, 10))).size, [allMeals]);
  const averages = useMemo(() => Object.fromEntries(nutrientCards.map(({ key }) => [key, totalFor(allMeals, key) / Math.max(1, completedDays)])) as Record<NutrientKey, number>, [allMeals, completedDays]);
  const preferred = useMemo(() => slots.map(({ slot, label }) => ({ slot, label, meal: preferredMeal(allMeals, slot) })), [allMeals]);
  const feedback = async (id: string, accurate: boolean) => {
    try { await api.feedback(id, accurate); await Promise.all(["habits", "today", "next"].map((key) => qc.invalidateQueries({ queryKey: [key] }))); toast(accurate ? copy.thanksThisPatternCanGuideYour : copy.thisPatternWillNoLongerGuide); }
    catch (e) { toast((e as Error).message); }
  };
  return <main className="stack habits-page">
    <header className="row between"><div><span className="eyebrow">{copy.yourHabits}</span><h1 className="page-title">{copy.habitGarden}</h1></div><button className="btn btn-soft" onClick={() => setLogOpen(true)}>{copy.logPastMeal}</button></header>
    <section className="living-hero habit-garden-card">
      <img className="habit-garden-image" width="360" height="170" alt="" src={`/illustrations/garden-${stats.confidence || "cold"}.svg`} />
      <p className="sub">{copy.growthReflectsHowMuchYouVe}</p>
      <div className="habit-garden-metrics"><div><strong>{loggedDays}</strong><span>{copy.loggedDays}</span></div><div><strong>{Number(stats.streak_days || 0)}</strong><span>{copy.loggingStreak}</span></div><div className={confidenceClass(stats.confidence)}><strong>{confidenceLabel(stats.confidence)}</strong><span>{copy.dataConfidence}</span></div></div>
    </section>
    <section className="card stack"><div><h2>{copy.yourFoodDna}</h2><p className="sub">{copy.averageNutritionCompletion}</p></div>
      {habits.isPending || meals.isPending ? <div className="shimmer" style={{ height: 180 }} /> : habits.isError || meals.isError ? <button className="btn btn-soft" onClick={() => { void habits.refetch(); void meals.refetch(); }}>{copy.retryPatterns}</button> : <div className="nutrition-donut-grid">{nutrientCards.map(({ key, label, color, unit }) => { const target = Number(targets[key] || 0); const average = averages[key]; const percentage = target ? Math.min(100, Math.round((average / target) * 100)) : 0; return <div className="nutrition-donut" key={key}><ProgressRing value={percentage} max={100} size={76} stroke={8}><strong style={{ color }}>{percentage}%</strong></ProgressRing><b>{label}</b><small>{Math.round(average)}{unit} avg</small></div>; })}</div>}
      <div className="insights-block"><h3>{copy.yourInsights}</h3>{habits.data?.insights.map((i) => <section className="habit-insight stack" key={i.id}><p>{i.text}</p>{i.id !== "cold_start" && <><small>{i.accurate === false ? copy.notUsedForRecommendations : copy.basedOnYourMealHistory}</small>{!!i.meal_ids?.length && <details><summary>{copy.mealsBehindThisPattern}</summary>{allMeals.filter((meal) => i.meal_ids?.includes(meal.id)).map((meal) => <p key={meal.id} className="sub">{meal.items.map((item) => item.name).join(", ")}</p>)}</details>}<div className="chips"><button className="chip" aria-pressed={i.accurate === true} onClick={() => void feedback(i.id, true)}>{copy.thisIsRight}</button><button className="chip" aria-pressed={i.accurate === false} onClick={() => void feedback(i.id, false)}>{copy.notReally}</button></div></>}</section>)}</div>
    </section>
    <section className="card stack"><div><h2>{copy.weeklyRhythm}</h2><p className="sub">{copy.weeklyRhythmDescription}</p></div><div className="habit-weekly-grid"><WeeklyMetric label={copy.mealsSkippedPerWeek} value={Number(stats.avg_skipped_meals_week || 0)} warning={Number(stats.avg_skipped_meals_week || 0) >= 1} /><WeeklyMetric label={copy.snacksPerWeek} value={Number(stats.avg_snacks_week || 0)} warning={Number(stats.avg_snacks_week || 0) >= 2} /><WeeklyMetric label={copy.friedShareWeek} value={Number(stats.avg_fried_share_week || 0)} warning={Number(stats.avg_fried_share_week || 0) >= 0.3} percent /><WeeklyMetric label={copy.eatingOutWeek} value={Number(stats.avg_eating_out_share_week || 0)} warning={Number(stats.avg_eating_out_share_week || 0) >= 1} times /></div></section>
    <section className="card stack"><div><h2>{copy.preferredMeals}</h2><p className="sub">{copy.mostRepeatedMeal}</p></div><div className="preferred-meals">{preferred.map(({ slot, label, meal }) => <div className="preferred-meal" key={slot}><span>{label}</span><b>{meal}</b></div>)}</div></section>
    <section className="card stack"><h2>{copy.thisWeek}</h2><p>{Math.round(Number(stats.avg_kcal_7 ?? stats.avg_kcal_all ?? 0))}{copy.kcal}{Math.round(Number(stats.avg_protein_7 ?? stats.avg_protein_all ?? 0))}{copy.gProtein}{Math.round(Number(stats.avg_fibre_7 ?? stats.avg_fibre_all ?? 0))}{copy.gFibre}</p><small>{copy.fromConfirmedPortionsSeeEachMeal}</small></section>
    <Link className="daily-nutrition-link" to="/today">{copy.viewDailyNutrition}</Link>
    <LogSheet open={logOpen} slot="lunch" onClose={() => setLogOpen(false)} onSaved={() => ["habits", "timeline", "today", "intake", "next"].forEach((key) => void qc.invalidateQueries({ queryKey: [key] }))} />
  </main>;
}
const copy = english.HabitsPage;
