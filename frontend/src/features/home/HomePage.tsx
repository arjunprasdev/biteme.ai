import { useJourney } from "../../lib/journey";
import { english } from "../../i18n/en";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight } from "lucide-react";
import { Brand, MacroBar, ProgressRing, Sheet, useToast } from "../../components/ui";
import EnvelopeView from "../../components/Envelope";
import { DishToken, SourceBadge } from "../../design-system/Food";
import { DEMO_MODE } from "../../lib/config";
import { api, ApiError } from "../../lib/api";
import { greeting, kcal } from "../../lib/format";
import type { RecoItem } from "../../lib/types";
export default function HomePage() {
  const today = useQuery({ queryKey: ["today"], queryFn: api.today }),
    me = useQuery({ queryKey: ["me"], queryFn: api.me });
  const t = today.data,
    next = useQuery({
      queryKey: ["next", t?.date, t?.current_slot, t?.consumed, me.data?.goal?.id, me.data?.profile],
      queryFn: api.nextMeal,
      enabled: !!t,
      staleTime: 5 * 60_000,
      refetchOnWindowFocus: false,
    });
  const env = next.data,
    pick = env && [...env.tiers.best, ...env.tiers.better, ...env.tiers.good][0];
  const [options, setOptions] = useJourney("options", false, true),
    [busy, setBusy] = useState(false);
  const qc = useQueryClient(),
    toast = useToast();
  async function choose(it: RecoItem) {
    try {
      await api.chooseHome(it.food_id, it.name, env?.context.preview_id);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) await next.refetch();
      throw error;
    }
    await qc.invalidateQueries({ queryKey: ["today"] });
  }
  return (
    <main className="stack">
      <header className="topbar">
        <Brand />
        {DEMO_MODE && <small>{copy.samplePreview}</small>}
        <Link to="/me" className="icon-btn" aria-label={copy.myProfile}>
          {(me.data?.profile?.display_name || "Me").slice(0, 1).toUpperCase()}
        </Link>
      </header>
      <section className={"living-hero stack home-hero-compact period-" + (t?.current_slot || "lunch")}>
        <div className="eyebrow">
          {greeting(t?.current_slot)}
          {me.data?.profile?.display_name ? ", " + me.data.profile.display_name : ""}
        </div>
        <h1>{copy.whatShouldIEatNext}</h1>
        {pick ? (
          <>
            <div className="row spread">
              <DishToken dish={pick} />
              <div className="home-pick-copy">
                <span className="eyebrow">
                  {copy.for}
                  {t?.current_slot}
                </span>
                <h2 className="home-dish-name">{pick.name}</h2>
                <SourceBadge source={pick.provenance} />
              </div>
            </div>
            <p>{pick.reasons[0]}</p>
            <div className="chips">
              <button
                className="btn btn-primary"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    await choose(pick);
                    toast(copy.choiceSavedConfirmAfterYourMeal);
                  } catch (e) {
                    toast((e as Error).message);
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                {copy.iLlHaveThis}
              </button>
              <button className="btn btn-soft" onClick={() => setOptions(true)}>
                {copy.seeOptions}
              </button>
            </div>
          </>
        ) : next.isError || today.isError ? (
          <button
            className="btn btn-soft"
            onClick={() => {
              void today.refetch();
              void next.refetch();
            }}
          >
            {copy.retrySuggestions}
          </button>
        ) : next.isPending ? (
          <div className="shimmer" style={{ height: 64 }} />
        ) : (
          <p>{copy.noSuitablePicksYetTryA}</p>
        )}
      </section>
      {t?.pending_followups.map((r) => (
        <Link key={r.id} className="followup-card" to={`/today?log=${r.id}`}>
          <div>
            <b>{r.chosen_name ? copy.pendingConfirmation : copy.mealFollowUp}</b>
            <p>{r.chosen_name || r.title}</p>
          </div>
          <ArrowUpRight />
        </Link>
      ))}
      {t && (
        <section className="card stack today-summary">
          <div className="row between"><h2>{copy.todaySoFar}</h2><Link className="text-link" to="/today">{copy.dailyNutrition}</Link></div>
          <div className="today-summary-body">
            <ProgressRing value={t.consumed.kcal} max={t.targets.kcal} size={112} stroke={10}><strong className="today-kcal">{kcal(t.consumed.kcal)}</strong><small className="muted">{copy.kcalToday}</small></ProgressRing>
            <div className="stack today-macros">
              <MacroBar label="Protein" value={t.consumed.protein_g} target={t.targets.protein_g} color="var(--best)" />
              <MacroBar label="Carbs" value={t.consumed.carbs_g} target={t.targets.carbs_g} color="var(--peach)" />
              <MacroBar label="Fat" value={t.consumed.fat_g} target={t.targets.fat_g} color="var(--better)" />
              <MacroBar label="Fibre" value={t.consumed.fibre_g} target={t.targets.fibre_g} color="var(--verified)" />
            </div>
          </div>
        </section>
      )}
      <div className="grid2">
        <Link className="action-card action-out" to="/scan">
          <img className="place-preview" alt="" width="360" height="260" src="/illustrations/table-1x.webp" />
          <div>
            <h3>{copy.eatingOut}</h3>
            <p>{copy.findAPickOnTheMenu}</p>
          </div>
        </Link>
        <Link className="action-card action-home" to="/cook">
          <img
            className="place-preview"
            alt=""
            width="360"
            height="260"
            src="/illustrations/welcome-1x.webp"
          />
          <div>
            <h3>{copy.cookAtHome}</h3>
            <p>{copy.startWithYourPantry}</p>
          </div>
        </Link>
      </div>
      {/* Legacy Today, so far summary retained for reference; the compact donut and macro summary above is now rendered. */}
      {/* {t && (
        <>
          <section className="spread">
            <h2>{copy.todaySoFar}</h2>
            <p className="sub">
              {kcal(t.consumed.kcal)}
              {copy.kcal}
              {Math.round(t.consumed.protein_g)}
              {copy.gProteinFromConfirmedMeals}
            </p>
            <Link className="text-link" to="/today">
              {copy.dailyNutrition}
            </Link>
          </section>
          <Link className="row spread" to="/habits">
            <Sprout />
            <div>
              <h3>{copy.habitGarden}</h3>
              <p className="sub">{t.habit.insights[0]?.text || copy.yourConfirmedMealsHelpYourGarden}</p>
            </div>
          </Link>
        </>
      )} */}
      <Sheet open={options} onClose={() => setOptions(false)} label={copy.mealOptions}>
        {env && <EnvelopeView env={env} onChoose={choose} />}
        <button className="btn btn-ghost" onClick={() => setOptions(false)}>
          {copy.closeOptions}
        </button>
      </Sheet>
    </main>
  );
}

const copy = english.HomePage;
