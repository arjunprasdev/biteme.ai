import { useEffect, useState } from "react";
import { currentAccount, request, requestJson, RuntimeError } from "./client";
import type { EventEnvelope, TaskSummary } from "./contracts";
import { consume } from "./sse";
import { readValue, writeValue } from "./store";

/** Statuses where the server stream stops (finished or parked for the user). */
const SETTLED = new Set<string>(["succeeded", "partially_succeeded", "failed", "cancelled", "waiting_user"]);
const STREAM_END = new Set<string>(["task.finished", "task.failed", "waiting_user"]);
const MAX_STORED_EVENTS = 300;

export type StreamState = "idle" | "connecting" | "live" | "settled" | "error";

export interface TaskStream {
  events: EventEnvelope[];
  summary: TaskSummary | null;
  error: string | null;
  state: StreamState;
  /** Re-observe the task (does not re-run it). */
  reconnect: () => void;
}

/**
 * Follows GET /api/tasks/{id}/events with Last-Event-ID resume. Events are cached per account in
 * IndexedDB, so a reload replays what was seen and asks the server only for newer events.
 */
export function useTaskStream(taskId: string | null): TaskStream {
  const [events, setEvents] = useState<EventEnvelope[]>([]);
  const [summary, setSummary] = useState<TaskSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [state, setState] = useState<StreamState>("idle");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    setEvents([]);
    setSummary(null);
    setError(null);
    if (!taskId) {
      setState("idle");
      return;
    }
    const controller = new AbortController();
    const { signal } = controller;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let wake: (() => void) | undefined;
    const sleep = (ms: number) =>
      new Promise<void>((resolve) => {
        wake = resolve;
        timer = setTimeout(resolve, ms);
      });
    const path = `/tasks/${encodeURIComponent(taskId)}`;
    const lastSeq = (list: EventEnvelope[]) => (list.length ? list[list.length - 1].seq : 0);

    const follow = async () => {
      setState("connecting");
      const owner = await currentAccount();
      const cacheKey = `${owner}:events:${taskId}`;
      let history = (await readValue<EventEnvelope[]>(cacheKey).catch(() => undefined)) ?? [];
      if (signal.aborted) return;
      setEvents(history);
      let delay = 1000;
      while (!signal.aborted) {
        try {
          const s = await requestJson<TaskSummary>(path, { signal }, owner);
          if (signal.aborted) return;
          setSummary(s);
          const cursor = lastSeq(history);
          if (SETTLED.has(s.status) && cursor >= s.last_seq) {
            setState("settled");
            return;
          }
          const res = await request(
            `${path}/events`,
            { signal, headers: { Accept: "text/event-stream", "Last-Event-ID": String(cursor) } },
            owner,
          );
          if (!res.body) throw new RuntimeError(0, "no_stream", "Live progress is unavailable in this browser.");
          setState("live");
          await consume(res.body, async (e) => {
            if (signal.aborted) return false;
            if (e.task_id !== taskId || e.seq <= lastSeq(history)) return true;
            history = [...history, e].slice(-MAX_STORED_EVENTS);
            await writeValue(cacheKey, history).catch(() => undefined);
            if (!signal.aborted) {
              setEvents(history);
              setError(null);
            }
            delay = 1000;
            return !STREAM_END.has(e.type);
          });
        } catch (e) {
          if (signal.aborted) return;
          setError(e instanceof Error ? e.message : String(e));
          setState("error");
          if (e instanceof RuntimeError && (e.status === 401 || e.status === 403 || e.status === 404)) return;
          await sleep(delay);
          delay = Math.min(delay * 2, 15000);
          continue;
        }
        // Stream closed (task parked, finished or server time limit): re-check the summary shortly.
        await sleep(250);
      }
    };

    follow().catch((e: unknown) => {
      if (signal.aborted) return;
      setError(e instanceof Error ? e.message : String(e));
      setState("error");
    });

    return () => {
      controller.abort();
      if (timer !== undefined) clearTimeout(timer);
      wake?.();
    };
  }, [taskId, attempt]);

  return { events, summary, error, state, reconnect: () => setAttempt((n) => n + 1) };
}
