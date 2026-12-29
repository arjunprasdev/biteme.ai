import type { EventEnvelope, RecoItemCard } from "../lib/runtime/contracts";
import { NutritionPanel } from "./NutritionProvenance";

export interface ReferenceIngredient {
  ingredient: string;
  grams?: number | null;
}

export interface ComponentReference {
  foodId: number;
  ingredients: ReferenceIngredient[];
}

const TIER_LABEL = { best: "Best", better: "Better", good: "Good" } as const;

/**
 * One server-ranked meal combo. Tier, order, anchor and totals come from the backend unchanged; component
 * upgrades never recompute the combo total here. `onChoose` expresses intent only — it does not log a meal.
 */
export default function MealComboCard({
  item,
  events,
  references = [],
  refining = false,
  onChoose,
  choosing = false,
}: {
  item: RecoItemCard;
  events?: readonly EventEnvelope[];
  references?: ComponentReference[];
  refining?: boolean;
  onChoose?: () => void;
  choosing?: boolean;
}) {
  return (
    <article className="card np-combo" aria-label={item.title}>
      <div className="np-head">
        <span className="pill">{TIER_LABEL[item.tier]}</span>
        {item.is_anchor && <span className="pill">Your requested dish</span>}
      </div>
      <h3 className="np-title">{item.title}</h3>
      <NutritionPanel nutrition={item.nutrition} chip={item.source_chip ?? null} events={events} refining={refining} />
      <h4 className="np-subtitle">In this meal</h4>
      {item.components.map((c, i) => {
        const ref = c.food_id != null ? references.find((r) => r.foodId === c.food_id) : undefined;
        return (
          <div className="np-component" key={`${c.food_id ?? "c"}:${i}`}>
            <strong>{c.name}</strong>
            <span className="muted">{String(c.role).replace(/_/g, " ")}</span>
            {c.nutrition && <NutritionPanel nutrition={c.nutrition} events={events} refining={refining} />}
            <details>
              <summary>Reference ingredients</summary>
              {ref && ref.ingredients.length ? (
                <>
                  <p className="muted">From a matched reference recipe — actual preparation may differ.</p>
                  <ul>
                    {ref.ingredients.map((x, j) => (
                      <li key={j}>
                        {x.ingredient}
                        {typeof x.grams === "number" && Number.isFinite(x.grams) && x.grams >= 0 ? ` · ${x.grams} g` : ""}
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <p className="muted">No reference ingredients available.</p>
              )}
            </details>
          </div>
        );
      })}
      {item.reasons?.length ? (
        <ul className="np-list">{item.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
      ) : null}
      {item.tweaks?.length ? (
        <ul className="np-list muted">{item.tweaks.map((t, i) => <li key={i}>{t}</li>)}</ul>
      ) : null}
      {onChoose && (
        <button type="button" className="btn btn-primary" disabled={choosing} onClick={onChoose}>
          {choosing ? "Saving…" : "Choose this meal"}
        </button>
      )}
    </article>
  );
}
