/** Placeholder shaped like MealComboCard (tier pills, title, 8-metric grid, components). Not a progress bar. */
export function RecoSkeleton({ count = 3, label }: { count?: number; label?: string | null }) {
  return (
    <div className="rc-list" aria-busy="true">
      <span className="rc-status" role="status">{label ?? "Loading meal combos"}</span>
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="card rc-skel" aria-hidden="true">
          <div className="rc-row"><span className="rc-bar rc-pill" /><span className="rc-bar rc-pill" /></div>
          <span className="rc-bar rc-title" />
          <div className="rc-skel-grid">{Array.from({ length: 8 }, (_, j) => <span key={j} className="rc-bar rc-cell" />)}</div>
          <span className="rc-bar rc-line" />
          <span className="rc-bar rc-line rc-short" />
        </div>
      ))}
    </div>
  );
}
