import { useCallback, useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { requestJson } from "../lib/runtime/client";
import type { TaskSummary, UndoCard } from "../lib/runtime/contracts";
import { RUNTIME_ENABLED } from "../lib/runtime/flags";
import { drainQueuedLogs, QUEUE_EVENT, queuedLogCount, UNDO_EVENT, undoAction } from "../lib/runtime/useAction";
import { useTaskStream } from "../lib/runtime/useTaskStream";
import RuntimeLog from "./RuntimeLog";
import "./runtime.css";

const UNDO_VISIBLE_MS = 10_000;
const words = (s: string) => s.replace(/_/g, " ");
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** F1 shell: resume banner, task progress, offline queue status, 10 s undo toast. Off unless VITE_RUNTIME_V3=true. */
export default function RuntimeFoundation() {
  return RUNTIME_ENABLED ? <RuntimePanel /> : null;
}

function RuntimePanel() {
  const qc = useQueryClient();
  const active = useQuery({
    queryKey: ["runtime", "active-tasks"],
    queryFn: () => requestJson<{ tasks: TaskSummary[] }>("/tasks/active"),
    refetchInterval: 15_000,
    retry: 1,
  });
  const tasks = active.data?.tasks ?? [];
  const [openTask, setOpenTask] = useState<string | null>(null);
  const stream = useTaskStream(openTask);
  const [undos, setUndos] = useState<UndoCard[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [queued, setQueued] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);

  const refreshQueue = useCallback(() => {
    queuedLogCount().then(setQueued).catch(() => setQueued(0));
  }, []);

  const flush = useCallback(() => {
    if (!navigator.onLine) {
      refreshQueue();
      return;
    }
    drainQueuedLogs()
      .then((r) => {
        if (r.sent) void qc.invalidateQueries();
        if (r.failures.length) setNotice(r.failures[0]);
      })
      .catch((e: unknown) => setNotice(message(e)))
      .finally(refreshQueue);
  }, [qc, refreshQueue]);

  useEffect(() => {
    const timers = new Map<string, ReturnType<typeof setTimeout>>();
    const onUndo = (ev: Event) => {
      const card = (ev as CustomEvent<UndoCard>).detail;
      if (!card) return;
      setUndos((cur) => [...cur.filter((c) => c.action_id !== card.action_id), card]);
      const ms = Math.max(0, Math.min(UNDO_VISIBLE_MS, Date.parse(card.expires_at) - Date.now()));
      const previous = timers.get(card.action_id);
      if (previous !== undefined) clearTimeout(previous);
      timers.set(
        card.action_id,
        setTimeout(() => {
          timers.delete(card.action_id);
          setUndos((cur) => cur.filter((c) => c.action_id !== card.action_id));
        }, ms),
      );
    };
    const onMessage = (ev: MessageEvent) => {
      const d: unknown = ev.data;
      if (d && typeof d === "object" && (d as { type?: unknown }).type === "biteme:sync") flush();
    };
    window.addEventListener(UNDO_EVENT, onUndo);
    window.addEventListener("online", flush);
    window.addEventListener(QUEUE_EVENT, flush);
    navigator.serviceWorker?.addEventListener("message", onMessage);
    flush();
    return () => {
      window.removeEventListener(UNDO_EVENT, onUndo);
      window.removeEventListener("online", flush);
      window.removeEventListener(QUEUE_EVENT, flush);
      navigator.serviceWorker?.removeEventListener("message", onMessage);
      timers.forEach((t) => clearTimeout(t));
    };
  }, [flush]);

  const undo = async (card: UndoCard) => {
    setBusy(card.action_id);
    try {
      await undoAction(card.action_id);
      setUndos((cur) => cur.filter((c) => c.action_id !== card.action_id));
      setNotice(`Undone: ${card.label}`);
      await qc.invalidateQueries();
    } catch (e) {
      setNotice(message(e));
    } finally {
      setBusy(null);
    }
  };

  const taskCommand = async (t: TaskSummary, op: "cancel" | "resume") => {
    setBusy(t.task_id);
    try {
      await requestJson(`/tasks/${encodeURIComponent(t.task_id)}/${op}`, {
        method: "POST",
        body: op === "resume" ? JSON.stringify({ input: {} }) : undefined,
      });
      await active.refetch();
      if (op === "resume") {
        if (openTask === t.task_id) stream.reconnect();
        else setOpenTask(t.task_id);
      }
    } catch (e) {
      setNotice(message(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="rt-panel" aria-label="Background activity">
      {active.isError && (
        <div className="insight rt-row" role="status">
          <span>Background tasks are unavailable right now.</span>
          <button type="button" className="btn" onClick={() => void active.refetch()}>Retry</button>
        </div>
      )}

      {tasks.length > 0 && (
        <div className="card rt-card">
          <strong>Continue where you left off</strong>
          <ul className="rt-list">
            {tasks.map((t) => (
              <li key={t.task_id} className="rt-row">
                <span>
                  {words(t.kind)} · {words(t.status)}
                  {t.step ? ` · ${words(t.step.name)}` : ""}
                </span>
                <span className="rt-actions">
                  <button type="button" className="btn" onClick={() => setOpenTask(t.task_id)}>View progress</button>
                  {t.status === "failed" ? (
                    <button type="button" className="btn" disabled={busy === t.task_id} onClick={() => void taskCommand(t, "resume")}>
                      Retry
                    </button>
                  ) : (
                    <button type="button" className="btn" disabled={busy === t.task_id} onClick={() => void taskCommand(t, "cancel")}>
                      Cancel
                    </button>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {openTask && (
        <div className="card rt-card" aria-live="polite">
          <strong>{stream.summary ? words(stream.summary.kind) : "Loading task…"}</strong>
          <span>
            {stream.summary ? words(stream.summary.status) : ""}
            {stream.summary?.step ? ` · ${words(stream.summary.step.name)}` : ""}
          </span>
          {stream.events.length === 0 && stream.state !== "error" && <span className="muted">Waiting for progress…</span>}
          <ul className="rt-list">
            {stream.events.slice(-5).map((e) => (
              <li key={e.seq} className="muted">{e.type}</li>
            ))}
          </ul>
          {stream.error && <span role="alert">{stream.error}</span>}
          <span className="rt-actions">
            <button type="button" className="btn" onClick={stream.reconnect}>Refresh progress</button>
            <button type="button" className="btn" onClick={() => setOpenTask(null)}>Close</button>
          </span>
        </div>
      )}

      {queued > 0 && (
        <div className="insight rt-row" role="status">
          <span>{queued} meal {queued === 1 ? "log is" : "logs are"} waiting to sync.</span>
          <button type="button" className="btn" onClick={flush}>Sync now</button>
        </div>
      )}

      {notice && (
        <div className="insight rt-row" role="status">
          <span>{notice}</span>
          <button type="button" className="btn" onClick={() => setNotice(null)}>Dismiss</button>
        </div>
      )}

      <RuntimeLog />

      <div className="rt-toasts" aria-live="polite">
        {undos.map((c) => (
          <div key={c.action_id} className="rt-toast" role="status">
            <span>{c.label}</span>
            <button type="button" className="btn" disabled={busy === c.action_id} onClick={() => void undo(c)}>
              Undo
            </button>
          </div>
        ))}
      </div>
    </section>
  );
}
