import { useMutation, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { currentAccount, isRetryable, requestJson, RuntimeError } from "./client";
import type { ActionResponse, UndoCard } from "./contracts";
import { keysWithPrefix, readValue, removeValue, writeValue } from "./store";

export const UNDO_EVENT = "biteme:undo";
export const QUEUE_EVENT = "biteme:queue";
export const SYNC_TAG = "biteme-f1-writes";

export interface ActionInput {
  args?: Record<string, unknown>;
  /** Keep the same key when retrying the same user intent; the server replays instead of repeating. */
  key?: string;
  /** Only after the user accepted a `needs_confirmation` prompt (confirm_write actions). */
  confirmed?: boolean;
}

export const newIdempotencyKey = (prefix = "ui") => `${prefix}:${crypto.randomUUID()}`;

export function executeAction<R = Record<string, unknown>>(name: string, input: ActionInput = {}, owner?: string) {
  const headers: Record<string, string> = {
    "X-Action-Channel": "ui",
    "Idempotency-Key": input.key ?? newIdempotencyKey(name),
  };
  if (input.confirmed) headers["X-Confirm"] = "true";
  return requestJson<ActionResponse<R>>(
    `/actions/${encodeURIComponent(name)}`,
    { method: "POST", headers, body: JSON.stringify(input.args ?? {}) },
    owner,
  );
}

export const needsConfirmation = (e: unknown): e is RuntimeError =>
  e instanceof RuntimeError && e.code === "needs_confirmation";

/** Shows the server's undo card in the shared toast (RuntimeFoundation). */
export function announceUndo(card: UndoCard | null | undefined): void {
  if (!card || typeof window === "undefined") return;
  if (Date.parse(card.expires_at) <= Date.now()) return;
  window.dispatchEvent(new CustomEvent<UndoCard>(UNDO_EVENT, { detail: card }));
}

export function undoAction(actionId: string) {
  return requestJson<ActionResponse>(`/actions/${encodeURIComponent(actionId)}/undo`, {
    method: "POST",
    headers: { "Idempotency-Key": `undo:${actionId}`, "X-Action-Channel": "ui" },
  });
}

export interface Optimistic<TCache> {
  queryKey: QueryKey;
  update: (current: TCache | undefined, args: Record<string, unknown>) => TCache;
}

export interface UseActionOptions<TCache> {
  optimistic?: Optimistic<TCache>;
  /** Queries to refresh after the action settles. Omit to refresh every query. */
  invalidate?: QueryKey[];
}

type RollbackContext<TCache> = { previous: TCache | undefined } | undefined;

export function useAction<R = Record<string, unknown>, TCache = unknown>(name: string, options: UseActionOptions<TCache> = {}) {
  const qc = useQueryClient();
  return useMutation<ActionResponse<R>, Error, ActionInput, RollbackContext<TCache>>({
    mutationFn: (input) => executeAction<R>(name, input),
    onMutate: async (input) => {
      const o = options.optimistic;
      if (!o) return undefined;
      await qc.cancelQueries({ queryKey: o.queryKey });
      const previous = qc.getQueryData<TCache>(o.queryKey);
      qc.setQueryData<TCache>(o.queryKey, o.update(previous, input.args ?? {}));
      return { previous };
    },
    onError: (_error, _input, context) => {
      const o = options.optimistic;
      if (o && context) qc.setQueryData<TCache>(o.queryKey, context.previous);
    },
    onSuccess: (res) => announceUndo(res.undo),
    onSettled: () => {
      if (!options.invalidate) {
        void qc.invalidateQueries();
        return;
      }
      for (const queryKey of options.invalidate) void qc.invalidateQueries({ queryKey });
    },
  });
}

// ---------------------------------------------------------------- offline meal-log queue
// Only reviewed v3 drafts are queued: confirm_log is idempotent per key and rejects a second
// confirmation of the same draft. Legacy POST /api/meals is never retried automatically.

interface QueuedConfirm {
  draftId: string;
  key: string;
  queuedAt: string;
}

const queuePrefix = (owner: string) => `${owner}:queue:confirm_log:`;

type SyncCapableRegistration = ServiceWorkerRegistration & { sync?: { register(tag: string): Promise<void> } };

async function requestBackgroundSync(): Promise<void> {
  if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) return;
  try {
    const reg = (await navigator.serviceWorker.getRegistration()) as SyncCapableRegistration | undefined;
    await reg?.sync?.register(SYNC_TAG);
  } catch {
    /* Background Sync unsupported: the queue drains on the next launch or "online" event. */
  }
}

export async function queueConfirmedLog(draftId: string): Promise<void> {
  const owner = await currentAccount();
  const item: QueuedConfirm = { draftId, key: `confirm:${draftId}`, queuedAt: new Date().toISOString() };
  await writeValue(queuePrefix(owner) + draftId, item);
  await requestBackgroundSync();
  window.dispatchEvent(new Event(QUEUE_EVENT));
}

export async function queuedLogCount(): Promise<number> {
  const owner = await currentAccount();
  return (await keysWithPrefix(queuePrefix(owner))).length;
}

export interface DrainResult {
  sent: number;
  remaining: number;
  failures: string[];
}

let draining: Promise<DrainResult> | null = null;

/** Sends queued confirmations in order; stops at the first retryable failure. Single-flight per tab. */
export function drainQueuedLogs(): Promise<DrainResult> {
  if (draining) return draining;
  draining = (async () => {
    const owner = await currentAccount();
    const out: DrainResult = { sent: 0, remaining: 0, failures: [] };
    const keys = await keysWithPrefix(queuePrefix(owner));
    for (let i = 0; i < keys.length; i++) {
      const item = await readValue<QueuedConfirm>(keys[i]);
      if (!item) continue;
      try {
        const res = await executeAction("confirm_log", { args: { draft_id: item.draftId }, key: item.key }, owner);
        await removeValue(keys[i]);
        out.sent += 1;
        announceUndo(res.undo);
      } catch (e) {
        if (e instanceof RuntimeError && e.code === "draft_already_logged") {
          await removeValue(keys[i]);
          continue;
        }
        if (e instanceof RuntimeError && !isRetryable(e) && e.status !== 401) {
          await removeValue(keys[i]);
          out.failures.push(`A queued meal couldn't be saved and was removed: ${e.message}`);
          continue;
        }
        out.failures.push(e instanceof Error ? e.message : String(e));
        out.remaining = keys.length - i;
        break;
      }
    }
    return out;
  })().finally(() => {
    draining = null;
  });
  return draining;
}
