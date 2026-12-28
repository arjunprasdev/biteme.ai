import { api } from "./api";
import { DEMO_MODE } from "./config";

export type PushState = "unsupported" | "needs-install" | "default" | "denied" | "granted";

const isIOS = () => /iphone|ipad|ipod/i.test(navigator.userAgent);
const isStandalone = () =>
  window.matchMedia("(display-mode: standalone)").matches ||
  (navigator as unknown as { standalone?: boolean }).standalone === true;

export function pushState(): PushState {
  if (isIOS() && !isStandalone()) return "needs-install"; // iOS delivers web push only to Home Screen apps
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window))
    return "unsupported";
  return Notification.permission as PushState;
}

function b64ToBytes(b64: string): Uint8Array<ArrayBuffer> {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

export async function registerSW(): Promise<ServiceWorkerRegistration | null> {
  if (!("serviceWorker" in navigator)) return null;
  return navigator.serviceWorker.register("/sw.js");
}

/** Must be called from a user gesture (button tap). */
export async function enablePush(): Promise<PushState> {
  const st = pushState();
  if (st === "unsupported" || st === "needs-install") return st;
  const perm = await Notification.requestPermission();
  if (perm !== "granted") return perm as PushState;
  if (DEMO_MODE) return "granted";
  const { key } = await api.pushKey();
  if (!key) throw new Error("Server has no VAPID key configured");
  const reg = (await navigator.serviceWorker.getRegistration()) ?? (await registerSW());
  if (!reg) return "unsupported";
  const sub =
    (await reg.pushManager.getSubscription()) ??
    (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(key) }));
  await api.pushSubscribe(sub.toJSON());
  return "granted";
}

export async function subscriptionState(): Promise<PushState> {
  const permission = pushState();
  if (permission !== "granted" || DEMO_MODE) return permission;
  const reg = await navigator.serviceWorker.getRegistration();
  return (await reg?.pushManager.getSubscription()) ? "granted" : "default";
}
export async function disablePush(): Promise<PushState> {
  const reg = await navigator.serviceWorker.getRegistration();
  const sub = await reg?.pushManager.getSubscription();
  if (sub) {
    await api.unsubscribe(sub.endpoint);
    await sub.unsubscribe();
  }
  return "default";
}
