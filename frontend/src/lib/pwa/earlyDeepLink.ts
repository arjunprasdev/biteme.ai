/**
 * F7: a notification tap can reach an open tab while it is still on the sign-in splash, before App mounts its own
 * "open-url" listener. Until then, put the URL into history so BrowserRouter starts on it (e.g. /today?log=<id>).
 * Once the app has rendered, App's listener handles the message and this one does nothing.
 */
export function isAppPath(url: unknown): url is string {
  return typeof url === "string" && url.startsWith("/") && !url.startsWith("//") && !url.includes("\\");
}

function onMessage(e: MessageEvent) {
  const d = e.data as { type?: unknown; url?: unknown } | null;
  if (!d || d.type !== "open-url" || !isAppPath(d.url)) return;
  if (!document.querySelector(".splash-brand")) return;
  window.history.replaceState(window.history.state, "", d.url);
}

if (typeof navigator !== "undefined" && "serviceWorker" in navigator) {
  navigator.serviceWorker.addEventListener("message", onMessage);
}
