import { useEffect, useState } from 'react';
import { account, json, request, RuntimeError } from './client';
import type { EventEnvelope, TaskSummary } from './contracts';
import { consume } from './sse';
import { read, write } from './store';
const terminal = new Set(['succeeded','partially_succeeded','failed','cancelled','waiting_user']);
export function useTaskStream(taskId: string | null) {
  const [events, setEvents] = useState<EventEnvelope[]>([]);
  const [summary, setSummary] = useState<TaskSummary | null>(null);
  const [error, setError] = useState('');
  const [generation, retry] = useState(0);
  useEffect(() => {
    setEvents([]); setSummary(null); setError('');
    if (!taskId) return;
    const abort = new AbortController(); const signal = abort.signal;
    const path = `/tasks/${encodeURIComponent(taskId)}`;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let wake: (() => void) | undefined;
    const run = async () => {
      const owner = await account(), key = `${owner}:events:${taskId}`;
      let history = await read<EventEnvelope[]>(key) ?? [];
      if (signal.aborted) return; setEvents(history);
      let delay = 1000;
      while (!signal.aborted) {
        try {
          const s = await json<TaskSummary>(path, {signal}, owner); if (signal.aborted) return;
          setSummary(s);
          const cursor = history[history.length - 1]?.seq ?? 0;
          if (terminal.has(s.status) && cursor >= s.last_seq) return;
          const r = await request(`${path}/events`, {signal, headers: {'Last-Event-ID': String(cursor), Accept: 'text/event-stream'}}, owner);
          if (!r.body) throw new Error('Missing event stream');
          await consume(r.body, async e => {
            if (signal.aborted) return false;
            if (e.task_id !== taskId || e.seq <= (history[history.length - 1]?.seq ?? 0)) return true;
            history = [...history, e]; await write(key, history);
            if (!signal.aborted) { setEvents(history); setError(''); }
            delay = 1000;
            return !['task.finished','task.failed','waiting_user'].includes(e.type);
          });
        } catch (e) {
          if (signal.aborted) return;
          setError((e as Error).message);
          if (e instanceof RuntimeError && [401,403,404].includes(e.status)) return;
        }
        await new Promise<void>(resolve => { wake = resolve; timer = setTimeout(resolve, delay); });
        delay = Math.min(delay * 2, 15000);
      }
    };
    void run().catch(e => { if (!signal.aborted) setError(String(e)); });
    return () => { abort.abort(); clearTimeout(timer); wake?.(); };
  }, [taskId, generation]);
  return {events, summary, error, reconnect: () => retry(n => n + 1)};
}
