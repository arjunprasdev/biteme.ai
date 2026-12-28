import { API_BASE, DEMO_MODE } from "./config";
import { accessToken } from "./supabase";
import { toSpeechWav } from "./wav";

import type {
  Envelope,
  FollowupDetail,
  HabitProfile,
  Me,
  MealItem,
  ParsedItem,
  ScanStatus,
  Slot,
  Today,
  VoiceTurn,
} from "./types";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = await accessToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "network", "Can't reach BiteMe.ai — check your connection and try again.");
  }
  if (!res.ok) {
    let code = "error",
      message = `Request failed (${res.status})`;
    try {
      // Backend errors are always {error: {code, message}}; `detail` covers proxies/older servers.
      const b = await res.json();
      code = b?.error?.code ?? code;
      const detail = Array.isArray(b?.detail) ? b.detail[0]?.msg : b?.detail;
      message = b?.error?.message ?? detail ?? message;
    } catch {
      /* not json */
    }
    throw new ApiError(res.status, code, message);
  }
  return res.json() as Promise<T>;
}
const j = (b: unknown) => JSON.stringify(b);

export interface MealLogBody {
  slot: Slot;
  location?: "restaurant" | "home" | "other";
  source?: "manual" | "voice" | "followup" | "reco";
  reco_session_id?: string | null;
  reminder_id?: string | null;
  items: Omit<MealItem, "id">[];
  eaten_at?: string;
  local_date?: string;
}

const real = {
  targets: (values: Record<string, number>) =>
    req<import("./types").Targets>("/me/targets", { method: "PUT", body: j(values) }),
  chooseHome: (food_id: number | null, name: string, preview_id?: string) =>
    req<{ ok: boolean }>("/home-choice", {
      method: "POST",
      body: j(food_id ? { food_id } : { name, preview_id }),
    }),
  reference: (id: number) =>
    req<{
      name: string;
      serving_g: number | null;
      ingredients: { ingredient: string; grams: number | null }[];
    }>(`/foods/${id}/reference`),
  recommendation: (id:string) => req<Envelope>(`/recommendations/${encodeURIComponent(id)}`),
  nextMeal: () => req<Envelope>("/home-preview"),
  meals: (days = 7) => req<import("./types").Meal[]>(`/meals?days=${days}`),
  feedback: (id: string, accurate: boolean) =>
    req<{ ok: boolean }>(`/habits/${id}/feedback`, { method: "PUT", body: j({ accurate }) }),
  choose: (rid: string, item_id: string) =>
    req<{ ok: boolean }>(`/reminders/${rid}/choice`, { method: "PUT", body: j({ item_id }) }),
  review: (files: Blob[], text: string) => {
    const form = new FormData();
    files.forEach((file, i) => form.append("files", file, `page-${i}.jpg`));
    form.append("menu_text", text);
    return req<{ items: import("./types").MenuLine[] }>("/menu-review", { method: "POST", body: form });
  },
  rankMenu: (items: import("./types").MenuLine[], restaurant_name: string) =>
    req<Envelope>("/verified-menu", { method: "POST", body: j({ items, restaurant_name }) }),
  me: () => req<Me>("/me"),
  putProfile: (b: Record<string, unknown>) => req<Me>("/me/profile", { method: "PUT", body: j(b) }),
  homeReco: (b: { text?: string; dishes?: string[]; ingredients?: string[]; slot?: Slot; quick?: boolean }) =>
    req<Envelope>("/home-recommendations", { method: "POST", body: j(b) }),
  createScan: (files: Blob[], opts: { menuText?: string; restaurantName?: string; slot?: Slot }) => {
    const fd = new FormData();
    files.forEach((f, i) => fd.append("files", f, `menu-${i}.jpg`));
    if (opts.menuText) fd.append("menu_text", opts.menuText);
    if (opts.restaurantName) fd.append("restaurant_name", opts.restaurantName);
    if (opts.slot) fd.append("slot", opts.slot);
    return req<{ scan_id: string }>("/menu-scans", { method: "POST", body: fd });
  },
  getScan: (id: string) => req<ScanStatus>(`/menu-scans/${id}`),
  today: () => req<Today>("/intake/today"),
  intakeForDay: (date: string) => req<Today>(`/intake/today?date=${encodeURIComponent(date)}`),
  parseMeal: (text: string) =>
    req<{ items: ParsedItem[]; slot: Slot | null }>("/intake/parse", { method: "POST", body: j({ text }) }),
  logMeal: (b: MealLogBody) =>
    req<{ meal_id: string; local_date?: string; today: Today }>("/meals", { method: "POST", body: j(b) }),
  deleteMeal: (id: string) => req<{ ok: boolean }>(`/meals/${id}`, { method: "DELETE" }),
  reminder: (id: string) => req<FollowupDetail>(`/reminders/${id}`),
  answerReminder: (id: string, b: { slot: Slot; location: string; items: Omit<MealItem, "id">[] }) =>
    req<{ meal_id: string; today: Today }>(`/reminders/${id}/answer`, { method: "POST", body: j(b) }),
  dismissReminder: (id: string, skipped_meal: boolean) =>
    req<{ ok: boolean }>(`/reminders/${id}/dismiss`, { method: "POST", body: j({ skipped_meal }) }),
  testFollowup: () =>
    req<{ reminder_id: string; due_in_sec: number }>("/reminders/test/followup", { method: "POST" }),
  habits: () => req<HabitProfile>("/habits"),
  voiceTurn: async (audio: Blob, language: string) => {
    const fd = new FormData();
    fd.append("audio", await toSpeechWav(audio), "turn.wav");
    fd.append("language", language);
    return req<VoiceTurn>("/voice/turn", { method: "POST", body: fd });
  },
  voiceText: (text: string, language: string) =>
    req<VoiceTurn>("/voice/text", { method: "POST", body: j({ text, language }) }),
  pushKey: () => req<{ key: string | null }>("/push/public-key"),
  pushSubscribe: (s: PushSubscriptionJSON) =>
    req<{ ok: boolean }>("/push/subscribe", { method: "POST", body: j(s) }),
  unsubscribe: (endpoint: string) =>
    req<{ ok: boolean }>("/push/unsubscribe", { method: "POST", body: j({ endpoint }) }),
  pushTest: () => req<{ sent: number; errors: string[] }>("/push/test", { method: "POST" }),
};

export type Api = typeof real;
export const api: Api = DEMO_MODE
  ? new Proxy(real, {
      get:
        (_, key: keyof Api) =>
        async (...args: unknown[]) => {
          const { mock } = await import("./mock");
          const method = (mock as unknown as Record<string, (...args: unknown[]) => unknown>)[key];
          if (!method) throw new Error("This action needs a connected account.");
          return method(...args);
        },
    })
  : real;
