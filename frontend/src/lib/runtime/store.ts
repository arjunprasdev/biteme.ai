// Account-scoped durable state. No credentials are persisted here.
function db(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const r = indexedDB.open('biteme-f1', 1);
    r.onupgradeneeded = () => r.result.createObjectStore('state');
    r.onsuccess = () => resolve(r.result);
    r.onerror = () => reject(r.error);
  });
}
async function op<T>(mode: IDBTransactionMode, run: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const d = await db();
  try { return await new Promise<T>((resolve, reject) => {
    const tx = d.transaction('state', mode), r = run(tx.objectStore('state'));
    tx.oncomplete = () => resolve(r.result);
    tx.onabort = tx.onerror = () => reject(tx.error ?? r.error);
  }); } finally { d.close(); }
}
export const read = <T>(key: string) => op<T | undefined>('readonly', s => s.get(key));
export const write = (key: string, value: unknown) => op('readwrite', s => s.put(value, key));
export const remove = (key: string) => op('readwrite', s => s.delete(key));
export const keys = () => op('readonly', s => s.getAllKeys());
