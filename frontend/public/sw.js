/* BiteMe.ai service worker: offline shell + Web Push follow-ups to the OS notification banner.
 * F7: deep links resolved by sw-deeplink.js (same-origin only; reminders → /today?log=<id>), /you is an app route,
 * the asset cache is bounded, cache version bumped so the new worker replaces v1's cache. */
importScripts("/sw-deeplink.js");
const CACHE = "biteme-living-sage-v2";
const SHELL = ["/", "/manifest.webmanifest", "/brand/mark.svg", "/icons/icon-192.png", "/sw-deeplink.js"];
const ASSET_LIMIT = 120;
const DL = self.BiteMeDeepLink;

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});

async function trim(cache) {
  const keys = await cache.keys();
  const extra = keys.filter((r) => !SHELL.includes(new URL(r.url).pathname));
  for (const r of extra.slice(0, Math.max(0, extra.length - ASSET_LIMIT))) await cache.delete(r);
}

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.startsWith("/api")) return;
  if (e.request.mode === "navigate") {
    const appRoute = DL.APP_PATHS.test(url.pathname);
    e.respondWith(fetch(e.request).then(async (response) => {
      if (response.status === 404 && appRoute) return (await caches.match("/")) || response;
      return response;
    }).catch(async () => (await caches.match("/")) || Response.error()));
    return;
  }
  if (url.origin === location.origin && /\.(js|css|svg|png|webp|woff2|webmanifest)$/.test(url.pathname)) {
    e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request).then((res) => {
      if (res.ok) {
        const copy = res.clone();
        e.waitUntil(caches.open(CACHE).then((c) => c.put(e.request, copy).then(() => trim(c))));
      }
      return res;
    })));
  }
});

self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch { d = { body: e.data && e.data.text() }; }
  const title = d.title || "BiteMe.ai";
  const reminder = DL.reminderId(d);
  e.waitUntil(self.registration.showNotification(title, {
    body: d.body || "",
    icon: "/icons/icon-192.png",
    badge: "/icons/badge-96.png",
    tag: d.tag || "biteme",
    renotify: true,
    data: { url: typeof d.url === "string" ? d.url : null, reminder_id: reminder },
    actions: reminder ? [{ action: "log", title: "Log meal" }, { action: "later", title: "Later" }] : [],
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = DL.resolve(e.notification.data, e.action, location.origin);
  if (!url) return;
  e.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const same = all.filter((c) => new URL(c.url).origin === location.origin);
    const c = same.find((x) => x.focused) || same[0];
    if (c) {
      try { await c.focus(); } catch { /* focus can be refused; the message still moves the app */ }
      c.postMessage({ type: "open-url", url });
      return;
    }
    await self.clients.openWindow(url);
  })());
});
