import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { editFact, forgetFact, HOME_PICKS_KEY, listMemory, MEMORY_KEY, rememberFact, undoAction } from "../../lib/personal/api";
import {
  errorText, factLabel, groupFacts, isNote, normalizeFacts, undoFrom, validateFactText, type MemoryFact, type UndoChip,
} from "../../lib/personal/memoryView";
import UndoChips from "./UndoChips";

/** "What BiteMe.ai remembers": stated facts (add / edit / forget with undo) and notes (kept, not used for ranking). */
export default function MemoryPanel() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: [...MEMORY_KEY, "all"], queryFn: listMemory, staleTime: 15_000 });
  const [draft, setDraft] = useState("");
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [undo, setUndo] = useState<UndoChip[]>([]);
  const groups = groupFacts(q.data ?? []);

  const refresh = async () => {
    await Promise.all([qc.invalidateQueries({ queryKey: [...MEMORY_KEY] }), qc.invalidateQueries({ queryKey: [...HOME_PICKS_KEY] })]);
  };
  const run = async (key: string, fn: () => Promise<void>) => {
    setBusy(key); setMsg(null);
    try { await fn(); } catch (err) { setMsg({ kind: "err", text: errorText(err) }); } finally { setBusy(null); await refresh(); }
  };
  const pushUndo = (resp: unknown) => { const c = undoFrom(resp); if (c) setUndo((u) => [...u.filter((x) => x.action_id !== c.action_id), c]); };

  const add = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const bad = validateFactText(draft);
    if (bad) { setMsg({ kind: "err", text: bad }); return; }
    void run("add", async () => {
      const r = await rememberFact(draft);
      const saved = normalizeFacts((r as { result?: unknown } | null)?.result);
      pushUndo(r);
      setDraft("");
      setMsg(saved.length && saved.every(isNote)
        ? { kind: "ok", text: "Saved as a note. BiteMe.ai couldn't turn it into a food rule, so it won't change suggestions." }
        : { kind: "ok", text: "Remembered. Your next suggestions will use it." });
    });
  };
  const save = (f: MemoryFact) => {
    if (!editing) return;
    const bad = validateFactText(editing.text);
    if (bad) { setMsg({ kind: "err", text: bad }); return; }
    void run(f.id, async () => {
      const next = await editFact(f.id, editing.text);
      setEditing(null);
      setMsg({ kind: "ok", text: next && isNote(next) ? "Saved as a note (not used for suggestions)." : "Updated. Your next suggestions will use it." });
    });
  };
  const forget = (f: MemoryFact) => void run(f.id, async () => { pushUndo(await forgetFact(f.id)); setMsg({ kind: "ok", text: "Forgotten." }); });
  const onUndo = (c: UndoChip) => {
    setUndo((u) => u.filter((x) => x.action_id !== c.action_id));
    void run("undo", async () => { await undoAction(c.action_id); setMsg({ kind: "ok", text: "Undone." }); });
  };

  const row = (f: MemoryFact, note = false) => (
    <li key={f.id} className="pm-fact">
      {editing?.id === f.id ? (
        <form className="pm-edit" onSubmit={(e: FormEvent<HTMLFormElement>) => { e.preventDefault(); save(f); }}>
          <label className="pm-sr" htmlFor={`pm-e-${f.id}`}>Edit</label>
          <input id={`pm-e-${f.id}`} value={editing.text} maxLength={300} autoFocus
            onChange={(e: { target: HTMLInputElement }) => setEditing({ id: f.id, text: e.target.value })} />
          <button type="submit" className="btn" disabled={busy === f.id}>Save</button>
          <button type="button" className="btn pm-ghost" onClick={() => setEditing(null)}>Cancel</button>
        </form>
      ) : (
        <>
          <span className={`pm-tag${note ? " pm-tag-note" : ""}`}>{factLabel(f.fact_key)}</span>
          <span className="pm-text">{f.text}</span>
          <span className="pm-actions">
            <button type="button" className="pm-link" onClick={() => setEditing({ id: f.id, text: f.text })} disabled={!!busy}>Edit</button>
            <button type="button" className="pm-link pm-danger" onClick={() => forget(f)} disabled={!!busy} aria-label={`Forget: ${f.text}`}>Forget</button>
          </span>
        </>
      )}
    </li>
  );

  return (
    <section className="card pm-section" aria-labelledby="pm-mem-h">
      <h2 id="pm-mem-h">What BiteMe.ai remembers</h2>
      <p className="pm-muted">Things you told BiteMe.ai. Allergies, foods you avoid and your diet are always respected in suggestions.</p>
      <form className="pm-add" onSubmit={add}>
        <label htmlFor="pm-add-in" className="pm-sr">Tell BiteMe.ai something to remember</label>
        <input id="pm-add-in" value={draft} maxLength={300} placeholder="e.g. I don't eat mushrooms"
          onChange={(e: { target: HTMLInputElement }) => setDraft(e.target.value)} />
        <button type="submit" className="btn" disabled={busy === "add" || !draft.trim()}>Remember</button>
      </form>
      {msg && <p className={msg.kind === "err" ? "pm-err" : "pm-ok"} role={msg.kind === "err" ? "alert" : "status"}>{msg.text}</p>}
      <UndoChips chips={undo} onUndo={onUndo} onExpire={(id) => setUndo((u) => u.filter((x) => x.action_id !== id))} />
      {q.isError ? (
        <p className="pm-err" role="alert">Couldn't load your memory. <button type="button" className="pm-link" onClick={() => void q.refetch()}>Retry</button></p>
      ) : q.isPending ? (
        <p className="pm-muted">Loading…</p>
      ) : (
        <>
          {groups.stated.length ? <ul className="pm-list">{groups.stated.map((f) => row(f))}</ul>
            : <p className="pm-muted">Nothing yet. Tell BiteMe.ai a food you avoid, an allergy or your diet.</p>}
          {groups.notes.length > 0 && (
            <>
              <h3 className="pm-h3">Notes <span className="pm-muted">kept for you, not used for suggestions</span></h3>
              <ul className="pm-list">{groups.notes.map((f) => row(f, true))}</ul>
            </>
          )}
        </>
      )}
    </section>
  );
}
