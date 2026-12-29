import type { Nutrition, SourceChipCard } from "../lib/runtime/contracts";
import { useTaskStream } from "../lib/runtime/useTaskStream";
import { NutritionPanel } from "./NutritionProvenance";

/** `upgrade` from resolve_nutrition (B6): a shared research task whose events carry value.upgraded. */
export interface UpgradeHandle {
  task_id: string;
  status?: string;
  events_url?: string;
}

export function ResearchNutrition({
  nutrition,
  chip,
  upgrade,
}: {
  nutrition: Nutrition;
  chip?: SourceChipCard | null;
  upgrade?: UpgradeHandle | null;
}) {
  const watch = upgrade && nutrition.status === "provisional" ? upgrade.task_id : null;
  const stream = useTaskStream(watch);
  const refining = watch !== null && stream.state !== "error" && stream.state !== "settled";
  return (
    <>
      <NutritionPanel nutrition={nutrition} chip={chip} events={stream.events} refining={refining} />
      {watch !== null && stream.state === "error" && (
        <p className="muted" role="status">
          Couldn't check for better nutrition data.{" "}
          <button type="button" className="btn" onClick={stream.reconnect}>Try again</button>
        </p>
      )}
    </>
  );
}
