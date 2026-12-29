import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { HOME_PICKS_KEY, listMemory, MEMORY_KEY, setPatternStatus } from "../../lib/personal/api";
import { errorText, evidenceLine, groupFacts, withStatus, type MemoryFact } from "../../lib/personal/memoryView";

/**
 * Habit Garden context patterns (B8 inferred facts). "Not me" rejects one (it stops nudging suggestions and is
 * never re-asserted by later rebuilds); "That's me" accepts a rejected one back. Evidence = the server's meal count.
 * Embeddable in the v1 Garden page as <GardenPatterns />.
 */
export default function GardenPatterns() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: [...MEMORY_KEY, "all"], queryFn: listMemory, staleTime: 15_000 });
  const [local, setLocal] = useState<MemoryFact[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const facts = local ?? q.data ?? [];
  const g = groupFacts(facts);
  const learned = [...g.patterns, ...g.learned];

  const change = async (f: MemoryFact, status: "active" | "rejected") => {
    setBusy(f.id); setErr(null);
    setLocal(withStatus(facts, f.id, status));                       // optimistic
    try {
      await setPatternStatus(f.id, status);
    } catch (e) {
      setErr((e as { status?: number } | null)?.status === 409 ? "A newer pattern already covers this, so it can't be restored." : errorText(e));
    } finally {
      setBusy(null);
      await Promise.all([qc.invalidateQueries({ queryKey: [...MEMORY_KEY] }), qc.invalidateQueries({ queryKey: [...HOME_PICKS_KEY] })]);
      setLocal(null);
    }
  };

  return (
    <section className="card pm-section" aria-labelledby="pm-gp-h">
      <h2 id="pm-gp-h">Patterns BiteMe.ai noticed</h2>
      <p className="pm-muted">Learned from meals you logged (at least 3 meals across 2 weeks). They gently nudge suggestions — tell us if one isn't you.</p>
      {err && <p className="pm-err" role="alert">{err}</p>}
      {q.isError ? (
        <p className="pm-err" role="alert">Couldn't load patterns. <button type="button" className="pm-link" onClick={() => void q.refetch()}>Retry</button></p>
      ) : q.isPending && !local ? (
        <p className="pm-muted">Loading…</p>
      ) : learned.length === 0 && g.rejected.length === 0 ? (
        <p className="pm-muted">No patterns yet — keep logging meals and they'll grow here.</p>
      ) : (
        <ul className="pm-list">
          {learned.map((f) => (
            <li key={f.id} className="pm-fact pm-pattern">
              <span className="pm-text">{f.text}<span className="pm-evidence">{evidenceLine(f)}</span></span>
              <span className="pm-actions">
                <button type="button" className="pm-link pm-danger" disabled={busy === f.id} onClick={() => void change(f, "rejected")}
                  aria-label={`Not me: ${f.text}`}>Not me</button>
              </span>
            </li>
          ))}
          {g.rejected.map((f) => (
            <li key={f.id} className="pm-fact pm-pattern pm-rejected">
              <span className="pm-text"><s>{f.text}</s><span className="pm-evidence">You said this isn't you · not used</span></span>
              <span className="pm-actions">
                <button type="button" className="pm-link" disabled={busy === f.id} onClick={() => void change(f, "active")}
                  aria-label={`That's me: ${f.text}`}>That's me</button>
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
