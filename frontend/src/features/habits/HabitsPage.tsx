import { english } from "../../i18n/en";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../../lib/api";
import { useToast } from "../../components/ui";
import { SourceBadge, DishToken } from "../../design-system/Food";
export default function HabitsPage() {
  const habits = useQuery({ queryKey: ["habits"], queryFn: api.habits }),
    meals = useQuery({ queryKey: ["timeline"], queryFn: () => api.meals(28) });
  const qc = useQueryClient(),
    toast = useToast();
  async function feedback(id: string, accurate: boolean) {
    try {
      await api.feedback(id, accurate);
      await Promise.all(["habits", "today", "next"].map((key) => qc.invalidateQueries({ queryKey: [key] })));
      toast(accurate ? copy.thanksThisPatternCanGuideYour : copy.thisPatternWillNoLongerGuide);
    } catch (e) {
      toast((e as Error).message);
    }
  }
  return (
    <main className="stack">
      <header>
        <span className="eyebrow">{copy.yourHabits}</span>
        <h1 className="page-title">{copy.habitGarden}</h1>
      </header>
      <section className="living-hero">
        <img
          className="scene"
          width="360"
          height="260"
          alt=""
          src={"/illustrations/garden-" + (habits.data?.stats.confidence ?? "cold") + ".svg"}
        />
        <h2>
          {Number(habits.data?.stats.days_logged_28 || 0)}
          {copy.loggedDays}
        </h2>
        <p className="sub">{copy.growthReflectsHowMuchYouVe}</p>
      </section>
      <h2>{copy.yourFoodDna}</h2>
      {habits.isPending ? (
        <div className="shimmer" style={{ height: 72 }} />
      ) : habits.isError ? (
        <button onClick={() => habits.refetch()}>{copy.retryPatterns}</button>
      ) : (
        habits.data?.insights.map((i) => (
          <section className="spread stack" key={i.id}>
            <p>{i.text}</p>
            {i.id !== "cold_start" && (
              <>
                <small>
                  {i.accurate === false ? copy.notUsedForRecommendations : copy.basedOnYourMealHistory}
                </small>
                {!!i.meal_ids?.length && (
                  <details>
                    <summary>{copy.mealsBehindThisPattern}</summary>
                    {meals.data
                      ?.filter((m) => i.meal_ids?.includes(m.id))
                      .map((m) => (
                        <p key={m.id}>
                          <a href={"#meal-" + m.id}>
                            {new Date(m.eaten_at).toLocaleDateString()} ·{" "}
                            {m.items.map((it) => it.name).join(", ")}
                          </a>
                        </p>
                      ))}
                  </details>
                )}
                <div className="chips">
                  <button
                    className="chip"
                    aria-pressed={i.accurate === true}
                    onClick={() => feedback(i.id, true)}
                  >
                    {copy.thisIsRight}
                  </button>
                  <button
                    className="chip"
                    aria-pressed={i.accurate === false}
                    onClick={() => feedback(i.id, false)}
                  >
                    {copy.notReally}
                  </button>
                </div>
              </>
            )}
          </section>
        ))
      )}
      <h2>{copy.thisWeek}</h2>
      {habits.data?.stats.avg_kcal_7 != null && (
        <div className="card stack">
          <b>{copy.averagePerCompletedLoggedDay}</b>
          <p>
            {Math.round(Number(habits.data.stats.avg_kcal_7))}
            {copy.kcal}
            {Math.round(Number(habits.data.stats.avg_protein_7))}
            {copy.gProtein}
            {Math.round(Number(habits.data.stats.avg_fibre_7))}
            {copy.gFibre}
          </p>
          <small>{copy.fromConfirmedPortionsSeeEachMeal}</small>
        </div>
      )}
      <p className="sub">
        {Number(habits.data?.stats.days_logged_7 || 0)}
        {copy.daysWithMealsLogged}
        <Link to="/today">{copy.viewDailyNutrition}</Link>
      </p>
      <h2>{copy.foodTimeline}</h2>
      {meals.isError ? (
        <button onClick={() => meals.refetch()}>{copy.retryMealHistory}</button>
      ) : meals.isPending ? (
        <div className="shimmer" style={{ height: 80 }} />
      ) : !meals.data.length ? (
        <p>{copy.noConfirmedMealsYet}</p>
      ) : (
        meals.data.map((m) => (
          <section className="spread stack" id={"meal-" + m.id} key={m.id}>
            <span className="eyebrow">
              {new Date(m.eaten_at).toLocaleDateString()} · {m.slot}
            </span>
            {m.items.map((i, j) => (
              <div className="row" key={i.id ?? j}>
                <DishToken dish={i} />
                <div>
                  <b>{i.name}</b>
                  <p>
                    {i.servings}
                    {copy.servingS}
                    {Math.round(i.nutrition.kcal)}
                    {copy.kcal2}
                  </p>
                  <SourceBadge source={i.provenance} />
                </div>
              </div>
            ))}
          </section>
        ))
      )}
    </main>
  );
}

const copy = english.HabitsPage;
