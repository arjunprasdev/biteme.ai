// Photo bytes live outside the browser history quota. History entries only carry their IDs.
let connection: Promise<IDBDatabase> | undefined;
function database() {
  if (!connection)
    connection = new Promise<IDBDatabase>((resolve, reject) => {
      const req = indexedDB.open("biteme-menu-drafts", 1);
      req.onupgradeneeded = () => req.result.createObjectStore("pages");
      req.onerror = () => {
        connection = undefined;
        reject(req.error);
      };
      req.onsuccess = () => {
        const db = req.result;
        db.transaction("pages", "readwrite")
          .objectStore("pages")
          .delete(IDBKeyRange.upperBound(String(Date.now() - 24 * 60 * 60 * 1000)));
        resolve(db);
      };
    });
  return connection;
}
export async function savePage(blob: Blob) {
  const db = await database(),
    key = Date.now() + "-" + crypto.randomUUID();
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction("pages", "readwrite");
    tx.oncomplete = () => resolve();
    tx.onabort = () => reject(tx.error);
    tx.objectStore("pages").put(blob, key);
  });
  return key;
}
export async function readPage(key: string): Promise<Blob> {
  const db = await database();
  return new Promise((resolve, reject) => {
    const req = db.transaction("pages").objectStore("pages").get(key);
    req.onsuccess = () =>
      req.result ? resolve(req.result) : reject(Error("This menu photo expired. Please add it again."));
    req.onerror = () => reject(req.error);
  });
}
