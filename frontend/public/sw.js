/* BiteMe.ai service worker: offline shell + Web Push follow-ups to the OS notification banner. */
const CACHE = "biteme-living-sage-v1";
const SHELL = ["/", "/manifest.webmanifest", "/brand/mark.svg", "/icons/icon-192.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.startsWith("/api")) return;
  if (e.request.mode === "navigate") {
    const appRoute = /^\/(?:scan|cook|habits|today|me|onboarding|reco\/[^/]+)\/?$/.test(url.pathname);
    e.respondWith(fetch(e.request).then(async response => {
      if (response.status === 404 && appRoute) return (await caches.match("/")) || response;
      return response;
    }).catch(() => caches.match("/")));
    return;
  }
  if (url.origin === location.origin && /\.(js|css|svg|png|webmanifest)$/.test(url.pathname)) {
    e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request).then((res) => {
      if (res.ok) {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy));
      }
      return res;
    })));
  }
});

self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch { d = { body: e.data && e.data.text() }; }
  const title = d.title || "BiteMe.ai";
  e.waitUntil(self.registration.showNotification(title, {
    body: d.body || "",
    icon: "/icons/icon-192.png",
    badge: "/icons/badge-96.png",
    tag: d.tag || "biteme",
    renotify: true,
    data: { url: d.url || "/today" },
    actions: d.reminder_id ? [{ action: "log", title: "Log meal" }, { action: "later", title: "Later" }] : [],
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  if (e.action === "later") return;
  const url = (e.notification.data && e.notification.data.url) || "/today";
  e.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const c of all) {
      if (new URL(c.url).origin === location.origin) {
        await c.focus();
        c.postMessage({ type: "open-url", url });
        return;
      }
    }
    await self.clients.openWindow(url);
  })());
});


// Never persist bearer tokens in the worker. Wake authenticated open clients;
// the IndexedDB queue also drains on next foreground launch/network recovery.
self.addEventListener('sync', e => {
  if (e.tag !== 'biteme-f1-writes') return;
  e.waitUntil(self.clients.matchAll({type:'window',includeUncontrolled:true}).then(clients => {
    for (const client of clients) client.postMessage({type:'biteme:sync'});
  }));
});
