import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { requestJson } from "../../lib/runtime/client";
import type { EventEnvelope, RecoListCard } from "../../lib/runtime/contracts";
import { contextParts } from "../../lib/runtime/recoView";
import MealComboCard, { type ComponentReference } from "../MealComboCard";
import "./reco.css";

interface ReferenceResponse {
  ingredients?: { ingredient: string; grams: number | null }[];
}

const prefersReducedMotion = () =>
  typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/**
 * Context chip first, then server-ordered combos (anchor or Best #1 first). Cards already received are
 * revealed in that order with a short stagger (presentation only — no progress is implied).
 */
export default function RecoResults({
  list,
  context,
  events,
  stale = false,
}: {
  list: RecoListCard;
  context?: unknown;
  events?: readonly EventEnvelope[];
  stale?: boolean;
}) {
  const parts = contextParts(context ?? { slot: list.slot });
  const [shown, setShown] = useState(() => (prefersReducedMotion() ? list.items.length : 1));

  useEffect(() => {
    if (prefersReducedMotion()) {
      setShown(list.items.length);
      return;
    }
    setShown(1);
    const t = setInterval(() => setShown((n) => (n >= list.items.length ? n : n + 1)), 90);
    return () => clearInterval(t);
  }, [list]);

  const ids = Array.from(new Set(list.items.flatMap((i) => i.components.map((c) => c.food_id))
    .filter((id): id is number => typeof id === "number")));
  const refs = useQuery({
    queryKey: ["v3", "references", ids.join(",")],
    queryFn: async (): Promise<ComponentReference[]> => {
      const res = await Promise.allSettled(ids.map((id) => requestJson<ReferenceResponse>(`/foods/${id}/reference`)));
      return res.flatMap((r, i) => r.status === "fulfilled" && Array.isArray(r.value.ingredients)
        ? [{ foodId: ids[i], ingredients: r.value.ingredients }] : []);
    },
    enabled: ids.length > 0,
    staleTime: 3_600_000,
  });

  return (
    <div className="rc-list">
      {parts.length > 0 && (
        <div className="rc-row">
          <span className="pill rc-context">{parts.join(" · ")}</span>
          {stale && <span className="rc-status" role="status">Showing earlier picks while new ones are prepared</span>}
        </div>
      )}
      {list.headline && <h2 className="np-title">{list.headline}</h2>}
      {list.items.length === 0 && <p className="muted">No meal combos fit right now. Try another meal slot or dish.</p>}
      {list.items.slice(0, shown).map((item, i) => (
        <MealComboCard key={item.reco_item_id ?? `${item.rank}:${i}`} item={item} events={events} references={refs.data ?? []} />
      ))}
      {list.disclaimers.length > 0 && (
        <ul className="np-list muted">{list.disclaimers.map((d, i) => <li key={i}>{d}</li>)}</ul>
      )}
      {list.excluded.length > 0 && (
        <details>
          <summary>Not suggested ({list.excluded.length})</summary>
          <ul className="np-list">
            {list.excluded.map((e, i) => (
              <li key={i}>
                {String(e.name ?? e.title ?? "Item")}
                {typeof e.reason === "string" ? ` — ${e.reason}` : ""}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
