import { useEffect, useState } from "react";
import type { UndoChip } from "../../lib/personal/memoryView";

/** Undo chips for reversible writes (10 s UI window, CONTRACTS §4.4). Tapping calls `onUndo`. */
export default function UndoChips({ chips, onUndo, onExpire }: {
  chips: UndoChip[]; onUndo: (c: UndoChip) => void; onExpire: (id: string) => void;
}) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!chips.length) return;
    const t = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(t);
  }, [chips.length]);
  useEffect(() => { for (const c of chips) if (c.expires_at <= now) onExpire(c.action_id); }, [now]);
  const live = chips.filter((c) => c.expires_at > now);
  if (!live.length) return null;
  return (
    <div className="pm-undo" role="status" aria-live="polite">
      {live.map((c) => (
        <button key={c.action_id} type="button" className="pm-undo-chip" onClick={() => onUndo(c)}>
          {c.label} · Undo <span className="pm-muted">{Math.max(1, Math.ceil((c.expires_at - now) / 1000))}s</span>
        </button>
      ))}
    </div>
  );
}
