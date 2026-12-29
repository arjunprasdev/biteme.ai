/**
 * Small IndexedDB key/value store for drafts, task event history and the offline write queue.
 * Keys are always prefixed with the Supabase user id. Credentials are never stored here.
 */
const DB_NAME = "biteme-runtime";
const STORE = "state";
let opening: Promise<IDBDatabase> | null = null;

function openDb(): Promise<IDBDatabase> {
  if (typeof indexedDB === "undefined") return Promise.reject(new Error("Offline storage is unavailable in this browser."));
  if (!opening) {
    opening = new Promise<IDBDatabase>((resolve, reject) => {
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => {
        if (!req.result.objectStoreNames.contains(STORE)) req.result.createObjectStore(STORE);
      };
      req.onsuccess = () => {
        const db = req.result;
        db.onversionchange = () => {
          db.close();
          opening = null;
        };
        resolve(db);
      };
      req.onerror = () => {
        opening = null;
        reject(req.error ?? new Error("Couldn't open offline storage."));
      };
    });
  }
  return opening;
}

function run<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return openDb().then(
    (db) =>
      new Promise<T>((resolve, reject) => {
        const tx = db.transaction(STORE, mode);
        const req = fn(tx.objectStore(STORE));
        tx.oncomplete = () => resolve(req.result);
        tx.onerror = () => reject(tx.error ?? req.error ?? new Error("Offline storage error."));
        tx.onabort = () => reject(tx.error ?? new Error("Offline storage transaction aborted."));
      }),
  );
}

export function readValue<T>(key: string): Promise<T | undefined> {
  return run("readonly", (s) => s.get(key) as IDBRequest<T | undefined>);
}

export async function writeValue(key: string, value: unknown): Promise<void> {
  await run("readwrite", (s) => s.put(value, key));
}

export async function removeValue(key: string): Promise<void> {
  await run("readwrite", (s) => s.delete(key));
}

export async function keysWithPrefix(prefix: string): Promise<string[]> {
  const range = IDBKeyRange.bound(prefix, `${prefix}\uffff`);
  const keys = await run("readonly", (s) => s.getAllKeys(range));
  return keys.filter((k): k is string => typeof k === "string");
}
