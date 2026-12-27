import { api } from "./api";
import { env } from "./env";

export const pushSupport = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
export const isIOS = () => /iphone|ipad|ipod/i.test(navigator.userAgent);
export const isStandalone = () =>
  window.matchMedia("(display-mode: standalone)").matches || (navigator as unknown as { standalone?: boolean }).standalone === true;

export async function registerSW() {
  if ("serviceWorker" in navigator) return navigator.serviceWorker.register("/sw.js");
}

function b64ToUint8(b64: string) {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

/** Asks permission, subscribes this device and registers it with the backend. */
export async function enablePush(): Promise<"granted" | "denied" | "unsupported" | "needs-install" | "no-key"> {
  if (!pushSupport()) return isIOS() && !isStandalone() ? "needs-install" : "unsupported";
  if (!env.vapidPublicKey) return "no-key";
  const perm = await Notification.requestPermission();
  if (perm !== "granted") return "denied";
  const reg = (await navigator.serviceWorker.getRegistration()) || (await registerSW())!;
  await navigator.serviceWorker.ready;
  const sub = (await reg.pushManager.getSubscription()) ||
    (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToUint8(env.vapidPublicKey) }));
  await api.pushSubscribe(sub.toJSON());
  return "granted";
}
