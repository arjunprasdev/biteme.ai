import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import RecoResults from "../../components/reco/RecoResults";
import { RecoSkeleton } from "../../components/reco/RecoSkeleton";
import { requestJson } from "../../lib/runtime/client";
import type { Slot } from "../../lib/runtime/contracts";
import { currentStep, normalizeRecoList, stepCopy } from "../../lib/runtime/recoView";
import { useTaskStream } from "../../lib/runtime/useTaskStream";

interface HomePicks {
  status: "fresh" | "stale" | "missing";
  slot: Slot;
  local_date: string;
  picks: unknown;
  computed_at?: string;
  task_id?: string | null;
}

const SLOTS: Slot[] = ["breakfast", "lunch", "snack", "dinner"];

/** Home: cached picks from GET /api/home-picks render at once; a stale/missing cache refreshes in the background. */
export default function HomePicksV3() {
  const qc = useQueryClient();
  const [slot, setSlot] = useState<Slot | null>(null);
  const picks = useQuery({
    queryKey: ["v3", "home-picks", slot ?? "auto"],
    queryFn: () => requestJson<HomePicks>(`/home-picks${slot ? `?slot=${slot}` : ""}`),
    staleTime: 30_000,
  });
  const data = picks.data;
  const taskId = data && data.status !== "fresh" ? data.task_id ?? null : null;
  const stream = useTaskStream(taskId);
  const list = normalizeRecoList(data?.picks, "home");
  const step = currentStep(stream.events);

  useEffect(() => {
    if (stream.state === "settled") void qc.invalidateQueries({ queryKey: ["v3", "home-picks"] });
  }, [stream.state, qc]);

  return (
    <section className="rc-list" aria-label="Your picks">
      <div className="rc-row" role="group" aria-label="Meal">
        {SLOTS.map((s) => (
          <button
            key={s}
            type="button"
            className="pill"
            aria-pressed={(slot ?? data?.slot) === s}
            onClick={() => setSlot(s)}
          >
            {s}
          </button>
        ))}
      </div>
      {picks.isError ? (
        <div className="insight rc-row" role="status">
          <span>Couldn't load your picks.</span>
          <button type="button" className="btn" onClick={() => void picks.refetch()}>Retry</button>
        </div>
      ) : list && list.items.length > 0 ? (
        <RecoResults list={list} context={{ slot: data?.slot }} stale={data?.status !== "fresh"} />
      ) : taskId && stream.state !== "settled" && stream.state !== "error" ? (
        <RecoSkeleton label={step ? stepCopy(step) : "Preparing your picks"} />
      ) : picks.isPending ? (
        <RecoSkeleton label="Loading your picks" />
      ) : (
        <p className="muted">No picks yet for this meal. Try Cook for fresh suggestions.</p>
      )}
      {stream.state === "error" && stream.error && <span className="rc-status" role="status">{stream.error}</span>}
    </section>
  );
}
