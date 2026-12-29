import type { MenuItemReview, TileState } from "./menuView";

/**
 * Reload-safe scan state in IndexedDB (own tiny DB so it doesn't depend on F1's store internals).
 * Photos themselves are not stored — after a reload a failed page needs the photo picked again.
 */
export interface MenuSession {
  v: 1;
  owner: string;
  key: string;
  taskId: string;
  scanId: string;
  pageCount: number;
  restaurant: string;
  slot: string;
  items: MenuItemReview[] | null; // local edits (null = use the server card)
  dirty: boolean;                 // local edits not yet saved with verify_menu {draft: true}
  local: Record<number, { state: TileState; error?: string | null }>;
  retry: { page_no: number; taskId: string } | null;
  retryItems: Record<number, MenuItemReview[]>; // retried pages finished before local edits existed
  updatedAt: number;
}

const DB = "biteme-f4";
const STORE = "kv";
const KEY = "menu:current";

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function run<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open();
  try {
    return await new Promise<T>((resolve, reject) => {
      const req = fn(db.transaction(STORE, mode).objectStore(STORE));
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  } finally {
    db.close();
  }
}

export async function loadMenuSession(owner: string): Promise<MenuSession | null> {
  if (typeof indexedDB === "undefined") return null;
  try {
    const s = (await run("readonly", (st) => st.get(KEY))) as MenuSession | undefined;
    return s && s.v === 1 && s.owner === owner ? { ...s, retryItems: s.retryItems ?? {} } : null;
  } catch {
    return null;
  }
}

export async function saveMenuSession(s: MenuSession): Promise<void> {
  if (typeof indexedDB === "undefined") return;
  try { await run("readwrite", (st) => st.put({ ...s, updatedAt: Date.now() }, KEY)); } catch { /* best effort */ }
}

export async function clearMenuSession(): Promise<void> {
  if (typeof indexedDB === "undefined") return;
  try { await run("readwrite", (st) => st.delete(KEY)); } catch { /* best effort */ }
}
