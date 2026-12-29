import RuntimeLog from "./RuntimeLog";
import { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { DEMO_MODE } from '../lib/config';
const RUNTIME_ENABLED = import.meta.env.VITE_RUNTIME_V3 === "true" && !DEMO_MODE;
import { json } from '../lib/runtime/client';
import type { TaskSummary, UndoCard } from '../lib/runtime/contracts';
import { drainLogs } from '../lib/runtime/useAction';
import { useTaskStream } from '../lib/runtime/useTaskStream';
export default function RuntimeFoundation() {
  const qc = useQueryClient();
  const active = useQuery({queryKey:['runtime','active'], queryFn:()=>json<{tasks:TaskSummary[]}>('/tasks/active'), enabled:RUNTIME_ENABLED, refetchInterval:15000});
  const [id,setId] = useState<string|null>(null), [undos,setUndos] = useState<UndoCard[]>([]), [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  const task = useTaskStream(id);
  useEffect(()=>{
    const listener = (e: Event) => {
      const card = (e as CustomEvent<UndoCard>).detail;
      setUndos(old=>[...old.filter(x=>x.action_id!==card.action_id),card]);
      setTimeout(()=>setUndos(old=>old.filter(x=>x.action_id!==card.action_id)),Math.max(0,Math.min(10000,Date.parse(card.expires_at)-Date.now())));
    };
    const flush = () => { if (RUNTIME_ENABLED && navigator.onLine) void drainLogs(setError).then(()=>qc.invalidateQueries()).catch(e=>setError(String(e))); };
    const message = (e:MessageEvent)=>{if(e.data?.type==='biteme:sync') flush();};
    window.addEventListener('biteme:undo',listener); window.addEventListener('online',flush); window.addEventListener('biteme:queue',flush);
    navigator.serviceWorker?.addEventListener('message',message); flush();
    return ()=>{window.removeEventListener('biteme:undo',listener);window.removeEventListener('online',flush);window.removeEventListener('biteme:queue',flush);navigator.serviceWorker?.removeEventListener('message',message);};
  },[qc]);
  if(!RUNTIME_ENABLED) return null;
  const undo = async(card:UndoCard)=>{setBusy(true);try{await json(`/actions/${card.action_id}/undo`,{method:'POST',headers:{'Idempotency-Key':`undo:${card.action_id}`}});setUndos(old=>old.filter(x=>x.action_id!==card.action_id));await qc.invalidateQueries();}catch(e){setError((e as Error).message);}finally{setBusy(false);}};
  return <section aria-label="Background activity" className="stack">
    <RuntimeLog />
    {active.isError && <div className="insight" role="status">Background tasks unavailable. <button className="btn" onClick={()=>void active.refetch()}>Retry</button></div>}
    {!!active.data?.tasks.length && <div className="card stack"><b>Continue where you left off</b>{active.data.tasks.map(t=><button className="btn" key={t.task_id} onClick={()=>setId(t.task_id)}>{t.kind.replace(/_/g,' ')} · {t.status}</button>)}</div>}
    {id && <div className="card stack"><b>{task.summary?.kind ?? 'Loading task'}</b><span role="status">{task.summary?.status} {task.summary?.step?.name}</span>{task.events.slice(-5).map(e=><small key={e.seq}>{e.type}</small>)}{task.error && <span role="alert">{task.error}</span>}<button className="btn" onClick={task.reconnect}>Refresh progress</button><button className="btn" onClick={()=>setId(null)}>Close</button></div>}
    {undos.map(c=><div className="insight focus" role="status" key={c.action_id}>{c.label} <button className="btn" disabled={busy} onClick={()=>void undo(c)}>Undo</button></div>)}
    {error && <div role="alert" className="insight">{error} <button className="btn" onClick={()=>{setError('');void drainLogs(setError).catch(e=>setError(String(e)));}}>Retry queued logs</button></div>}
  </section>;
}
