import { useQuery } from "@tanstack/react-query";
import type { DaySummaryCard } from "../../lib/runtime/contracts";
import { executeAction, newIdempotencyKey, useAction } from "../../lib/runtime/useAction";

const isObj = (x: unknown): x is Record<string, unknown> => !!x && typeof x === "object" && !Array.isArray(x);

function toDay(result: unknown): DaySummaryCard | null {
  const c = isObj(result) && isObj(result.card) ? result.card : result;
  return isObj(c) && isObj(c.totals) ? (c as unknown as DaySummaryCard) : null;
}

const num = (x: unknown) => (typeof x === "number" && Number.isFinite(x) ? Math.round(x) : null);

function mealLabel(m: Record<string, unknown>): string {
  const items = Array.isArray(m.items)
    ? m.items.map((i) => (typeof i === "string" ? i : isObj(i) && typeof i.name === "string" ? i.name : "")).filter(Boolean)
    : [];
  return items.join(", ") || "Meal";
}

/** Today via actions: get_day (read) and delete_meal (reversible → undo toast). Refreshes on any invalidation. */
export default function TodayV3() {
  const day = useQuery({
    queryKey: ["v3", "day"],
    queryFn: async () => toDay((await executeAction("get_day", {})).result),
    refetchInterval: 60_000,
  });
  const remove = useAction("delete_meal", { invalidate: [["v3", "day"]] });
  const d = day.data;
  const kcal = num(d?.totals.kcal);
  const target = num(d?.targets.kcal);
  const left = num(d?.remaining.kcal);

  return (
    <section className="card rc-list" aria-label="Today">
      {day.isPending ? (
        <span className="rc-status" role="status">Loading today…</span>
      ) : day.isError || !d ? (
        <div className="rc-row" role="status">
          <span>Couldn't load today.</span>
          <button type="button" className="btn" onClick={() => void day.refetch()}>Retry</button>
        </div>
      ) : (
        <>
          <strong>{d.local_date}</strong>
          <span>
            {kcal ?? 0} kcal logged{target !== null ? ` of ${target}` : ""}
            {left !== null ? ` · ${Math.max(0, left)} left` : ""}
          </span>
          <span className="muted rc-status">Totals add up your logged meals; each meal keeps its own sources.</span>
          {d.meals.length === 0 ? (
            <p className="muted">Nothing logged yet today.</p>
          ) : (
            <ul className="rc-meals">
              {d.meals.map((m, i) => {
                const id = typeof m.id === "string" ? m.id : typeof m.meal_id === "string" ? m.meal_id : null;
                const mk = num(m.kcal) ?? (isObj(m.totals) ? num(m.totals.kcal) : null);
                return (
                  <li key={id ?? i} className="rc-row">
                    <span>
                      {typeof m.slot === "string" ? `${m.slot}: ` : ""}{mealLabel(m)}{mk !== null ? ` · ${mk} kcal` : ""}
                    </span>
                    {id && (
                      <button
                        type="button"
                        className="btn"
                        disabled={remove.isPending}
                        onClick={() => remove.mutate({ key: newIdempotencyKey("delete_meal"), args: { meal_id: id } })}
                      >
                        Delete
                      </button>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
          {remove.error && <p role="alert">{remove.error.message}</p>}
        </>
      )}
    </section>
  );
}
