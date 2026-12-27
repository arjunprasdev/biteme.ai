import type { GoalType, Provenance, Slot } from "./types";

export const kcal = (n: number | undefined) => Math.round(n ?? 0).toLocaleString("en-IN");
export const g = (n: number | undefined) => `${Math.round(n ?? 0)} g`;
export const SLOT_LABEL: Record<Slot, string> = { breakfast: "Breakfast", lunch: "Lunch", snack: "Snack", dinner: "Dinner" };
export const SLOT_EMOJI: Record<Slot, string> = { breakfast: "☀️", lunch: "🍛", snack: "🫖", dinner: "🌙" };
export const GOAL_LABEL: Record<GoalType, string> = {
  lose_weight: "Lose weight", gain_muscle: "Build muscle", maintain: "Maintain", manage_diabetes: "Manage blood sugar",
  heart_health: "Heart health", eat_balanced: "Eat balanced",
};
export const PROV_LABEL: Record<Provenance, string> = {
  declared: "Restaurant-declared", indb: "INDB reference", demo: "Demo value", estimate: "AI estimate", user: "You entered",
};
export function timeAgo(iso: string): string {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}
export const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
/** Prefer the server's meal slot (computed in the user's profile timezone) so the greeting matches the headline. */
export function greeting(slot?: Slot): string {
  if (slot) return slot === "breakfast" ? "Good morning" : slot === "dinner" ? "Good evening" : "Good afternoon";
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}
