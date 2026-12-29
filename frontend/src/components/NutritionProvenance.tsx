import { useId, useMemo, useRef, type MouseEvent } from "react";
import type { EventEnvelope, Nutrition, SourceChipCard } from "../lib/runtime/contracts";
import { applyUpgrades, metrics, metricText, NOT_AVAILABLE, safeSourceUrl, sourceLabel } from "../lib/runtime/nutritionView";
import "./nutrition-provenance.css";

const NO_EVENTS: readonly EventEnvelope[] = [];

/** Provenance chip; tapping opens the sources sheet (native <dialog>, no extra dependency). */
export function SourceChip({ nutrition, chip }: { nutrition: Nutrition; chip?: SourceChipCard | null }) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const label = sourceLabel(nutrition, chip);
  const sources = nutrition.sources ?? [];
  const confidence = Number.isFinite(nutrition.confidence) ? Math.round(nutrition.confidence * 100) : null;

  const open = () => {
    const d = ref.current;
    if (!d || d.open) return;
    if (typeof d.showModal === "function") d.showModal();
    else d.setAttribute("open", "");
  };
  const close = () => {
    const d = ref.current;
    if (!d) return;
    if (typeof d.close === "function") d.close();
    else d.removeAttribute("open");
  };

  return (
    <>
      <button type="button" className="pill np-chip" aria-haspopup="dialog" onClick={open}>
        {label}
      </button>
      <dialog
        ref={ref}
        className="np-dialog"
        aria-labelledby={titleId}
        onClick={(e: MouseEvent<HTMLDialogElement>) => {
          if (e.target === e.currentTarget) close();
        }}
      >
        <div className="np-dialog-body">
          <h2 id={titleId} className="np-title">Where these numbers come from</h2>
          <p><strong>{label}</strong></p>
          {nutrition.portion && <p>Portion: {nutrition.portion}</p>}
          <p>
            {nutrition.status === "provisional"
              ? "Provisional — these values may change when better evidence is found."
              : "Final for the available evidence. Actual preparation and portions may differ."}
          </p>
          {confidence !== null && <p className="muted">Confidence: {confidence}%</p>}
          {sources.length ? (
            <ul className="np-sources">
              {sources.map((s, i) => {
                const url = safeSourceUrl(s.url);
                return (
                  <li key={`${s.source_id ?? "s"}:${i}`}>
                    {url ? (
                      <a href={url} target="_blank" rel="noopener noreferrer">{s.title}</a>
                    ) : (
                      <strong>{s.title}</strong>
                    )}
                    {s.publisher && <div className="muted">{s.publisher}</div>}
                    {s.attribution && <div className="muted">{s.attribution}</div>}
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="muted">No reference source was supplied for this value.</p>
          )}
          <button type="button" className="btn" onClick={close}>Close</button>
        </div>
      </dialog>
    </>
  );
}

/**
 * Nutrition grid with provenance. Provisional values show server ranges and a refining shimmer; a matching
 * `value.upgraded` event replaces the value in place (one pulse, no layout shift; reduced motion respected).
 */
export function NutritionPanel({
  nutrition,
  events = NO_EVENTS,
  chip,
  refining = false,
}: {
  nutrition: Nutrition;
  events?: readonly EventEnvelope[];
  chip?: SourceChipCard | null;
  refining?: boolean;
}) {
  const shown = useMemo(() => applyUpgrades(nutrition, events), [nutrition, events]);
  const upgraded = shown !== nutrition;
  const status =
    shown.status === "provisional"
      ? refining ? "Refining with better sources…" : "Provisional estimate"
      : upgraded ? "Updated with better evidence" : "Final reference";
  const gridClass = ["np-grid", upgraded ? "np-upgraded" : "", shown.status === "provisional" && refining ? "np-refining" : ""]
    .filter(Boolean)
    .join(" ");

  return (
    <section className="np-panel" aria-label="Nutrition and sources">
      <div className="np-head">
        <SourceChip nutrition={shown} chip={upgraded ? null : chip} />
        <span className="np-status" role="status">{status}</span>
      </div>
      <div key={`${shown.resolution_id ?? "none"}:${shown.status}`} className={gridClass}>
        {metrics.map(([key, name, unit]) => {
          const value = metricText(shown, key);
          return (
            <div className="np-metric" key={key}>
              <span className="muted">{name}</span>
              <strong>
                {value}
                {value !== NOT_AVAILABLE && <small> {unit}</small>}
              </strong>
            </div>
          );
        })}
      </div>
      {shown.portion && <span className="muted np-note">Values are for {shown.portion}.</span>}
    </section>
  );
}
