import { useEffect, useState, type ChangeEvent } from "react";
import { currentAccount } from "../lib/runtime/client";
import type { LogDraftCard, Slot } from "../lib/runtime/contracts";
import { readValue, removeValue, writeValue } from "../lib/runtime/store";
import { newIdempotencyKey, queueConfirmedLog, useAction } from "../lib/runtime/useAction";
import { SourceChip } from "./NutritionProvenance";

const SLOTS: Slot[] = ["breakfast", "lunch", "snack", "dinner"];

interface LocalDraft {
  text: string;
  slot: Slot;
  key: string;
  card: LogDraftCard | null;
  pendingTaskId: string | null;
}

interface DraftLogResult {
  task_id: string;
  status: string;
  card?: LogDraftCard;
  draft_id?: string;
  error?: { message?: string } | null;
}

const blank = (): LocalDraft => ({ text: "", slot: "lunch", key: newIdempotencyKey("draft_log"), card: null, pendingTaskId: null });
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

/**
 * F1 resumable meal log on the v3 contract: text is kept on the device (IndexedDB), reviewed online with
 * draft_log, then confirm_log is queued and sent now or when the connection returns.
 */
export default function RuntimeLog() {
  const [owner, setOwner] = useState<string | null>(null);
  const [draft, setDraft] = useState<LocalDraft | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const drafting = useAction<DraftLogResult>("draft_log", { invalidate: [["runtime", "active-tasks"]] });

  useEffect(() => {
    let live = true;
    currentAccount()
      .then(async (id) => {
        const saved = await readValue<LocalDraft>(`${id}:draft:log`).catch(() => undefined);
        if (!live) return;
        setOwner(id);
        setDraft(saved ?? blank());
      })
      .catch((e: unknown) => {
        if (live) setNotice(message(e));
      });
    return () => {
      live = false;
    };
  }, []);

  const persist = (next: LocalDraft) => {
    setDraft(next);
    if (owner) writeValue(`${owner}:draft:log`, next).catch(() => setNotice("Couldn't save the draft on this device."));
  };

  const edit = (patch: Partial<Pick<LocalDraft, "text" | "slot">>) => {
    if (draft) persist({ ...draft, ...patch, key: newIdempotencyKey("draft_log"), card: null, pendingTaskId: null });
  };

  const review = async () => {
    if (!draft || !draft.text.trim()) return;
    if (!navigator.onLine) {
      setNotice("You're offline. Your text is saved on this device — review it when you're back online.");
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const res = await drafting.mutateAsync({ key: draft.key, args: { text: draft.text.trim(), slot: draft.slot } });
      const r = res.result;
      if (r.status === "succeeded" && r.card) persist({ ...draft, card: r.card, pendingTaskId: null });
      else if (r.status === "failed") setNotice(r.error?.message ?? "Couldn't understand that meal. Try rephrasing it.");
      else {
        persist({ ...draft, pendingTaskId: r.task_id });
        setNotice("Still working on it — follow it under “Continue where you left off”.");
      }
    } catch (e) {
      setNotice(message(e));
    } finally {
      setBusy(false);
    }
  };

  const confirm = async () => {
    if (!draft?.card || !owner) return;
    setBusy(true);
    try {
      await queueConfirmedLog(draft.card.draft_id);
      await removeValue(`${owner}:draft:log`);
      setDraft(blank());
      setNotice(navigator.onLine ? "Saving your meal…" : "Saved on this device. It will be logged when you're back online.");
    } catch (e) {
      setNotice(message(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <details className="card rt-card">
      <summary>Log a meal (resumable)</summary>
      {draft && (
        <div className="rt-card">
          <label className="rt-field">
            <span>What did you eat?</span>
            <textarea
              className="input"
              value={draft.text}
              maxLength={500}
              disabled={busy}
              onChange={(e: ChangeEvent<HTMLTextAreaElement>) => edit({ text: e.target.value })}
            />
          </label>
          <label className="rt-field">
            <span>Meal</span>
            <select className="input" value={draft.slot} disabled={busy} onChange={(e: ChangeEvent<HTMLSelectElement>) => edit({ slot: e.target.value as Slot })}>
              {SLOTS.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </label>
          <button type="button" className="btn" disabled={busy || !draft.text.trim()} onClick={() => void review()}>
            Review meal
          </button>
          {draft.card && (
            <div className="rt-card">
              <strong>
                Review {draft.card.slot ?? draft.slot}
                {draft.card.local_date ? ` · ${draft.card.local_date}` : ""}
              </strong>
              <ul className="rt-list">
                {draft.card.items.map((item, i) => (
                  <li key={i} className="rt-row">
                    <span>
                      {item.name} · {item.servings ?? 1} serving{item.servings === 1 || item.servings == null ? "" : "s"}
                      {item.nutrition ? ` · ${Math.round(item.nutrition.kcal)} kcal` : ""}
                    </span>
                    {item.nutrition && <SourceChip nutrition={item.nutrition} />}
                  </li>
                ))}
              </ul>
              <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void confirm()}>
                Confirm meal
              </button>
            </div>
          )}
        </div>
      )}
      {notice && <p role="status">{notice}</p>}
    </details>
  );
}
