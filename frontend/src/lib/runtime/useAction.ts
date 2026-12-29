import { useMutation, useQueryClient, type QueryKey } from '@tanstack/react-query';
import { account, json, RuntimeError } from './client';
import type { ActionResponse, UndoCard } from './contracts';
import { keys, read, remove, write } from './store';
export interface ActionInput { args: Record<string, unknown>; key: string; confirmed?: boolean }
export function execute(name: string, input: ActionInput, owner?: string) {
  return json<ActionResponse>(`/actions/${encodeURIComponent(name)}`, {method:'POST', headers: {
    'Idempotency-Key': input.key, 'X-Action-Channel':'ui', ...(input.confirmed ? {'X-Confirm':'true'} : {})
  }, body: JSON.stringify(input.args)}, owner);
}
export function announceUndo(card: UndoCard | null) {
  if (card && Date.parse(card.expires_at) > Date.now()) window.dispatchEvent(new CustomEvent('biteme:undo', {detail:card}));
}
export function useAction(name: string, optimistic?: {queryKey: QueryKey; update: (old: unknown, args: Record<string, unknown>) => unknown}) {
  const qc = useQueryClient();
  return useMutation({mutationFn: (input: ActionInput) => execute(name,input),
    onMutate: async input => {
      if (!optimistic) return;
      await qc.cancelQueries({queryKey:optimistic.queryKey});
      const old = qc.getQueryData(optimistic.queryKey);
      qc.setQueryData(optimistic.queryKey, optimistic.update(old,input.args)); return {old};
    }, onError: (_e,_input,ctx) => { if (optimistic && ctx) qc.setQueryData(optimistic.queryKey,ctx.old); },
    onSuccess: r => announceUndo(r.undo), onSettled: () => {void qc.invalidateQueries();}});
}
// Only queue already-reviewed v3 drafts. Legacy /meals is not idempotent in this branch.
export async function queueConfirmedLog(draftId: string, key = crypto.randomUUID()) {
  const owner = await account();
  await write(`${owner}:queue:${key}`, {args:{draft_id:draftId},key});
  const reg = await navigator.serviceWorker?.getRegistration();
  const sync = (reg as (ServiceWorkerRegistration & {sync?: {register(tag:string):Promise<void>}}) | undefined)?.sync;
  await sync?.register('biteme-f1-writes').catch(() => {});
  window.dispatchEvent(new Event('biteme:queue'));
}
let draining: Promise<void> | undefined;
export function drainLogs(onError: (message:string)=>void) {
  if (draining) return draining;
  draining = (async () => {
    const owner = await account();
    for (const k of await keys()) {
      if (typeof k !== 'string' || !k.startsWith(`${owner}:queue:`)) continue;
      const input = await read<ActionInput>(k); if (!input) continue;
      try { const r = await execute('confirm_log',input,owner); await remove(k); announceUndo(r.undo); }
      catch(e) { onError((e as Error).message); if (!(e instanceof RuntimeError) || e.status === 429 || e.status >= 500) break; }
    }
  })().finally(() => {draining = undefined;}); return draining;
}
