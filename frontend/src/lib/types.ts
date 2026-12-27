// Mirrors backend/app/domain/models.py (Response Envelope contract, ARCHITECTURE.md §9.3)
export type Tier = "declared" | "reference" | "estimated" | "user";
export type Bucket = "best" | "better" | "good" | "others" | "excluded";
export type GoalType = "weight_loss" | "muscle_gain" | "maintain" | "diabetes_aware" | "high_protein";

export interface Nutrition {
  kcal_low: number; kcal_high: number;
  protein_g?: number | null; carbs_g?: number | null; fat_g?: number | null; fiber_g?: number | null;
  tier: Tier; source_ref?: string | null; serving_desc?: string | null;
}
export interface RankedItem {
  id: string; name: string; name_original?: string | null; description?: string | null; price?: string | null;
  veg?: boolean | null; bucket: Bucket; score: number; breakdown: Record<string, number>;
  nutrition: Nutrition; reason?: string | null; adjustments: string[]; excluded_reason?: string | null;
}
export interface RecommendationData {
  session_id: string; kind: "restaurant" | "home"; restaurant_name?: string | null; meal_slot: string;
  meal_budget_kcal: number; best: RankedItem[]; better: RankedItem[]; good: RankedItem[];
  others: RankedItem[]; excluded: RankedItem[]; relative_best: boolean; total_items: number;
}
export interface Targets { kcal: number; protein_g: number; carbs_g: number; fat_g: number; fiber_g: number }
export interface IntakeSummary {
  today: Record<string, number>; targets: Targets | null; remaining: Record<string, number>;
  meal_slot: string; meal_budget: Record<string, number>;
}
export type Card =
  | { type: "recommendation"; data: RecommendationData }
  | { type: "intake_summary"; data: IntakeSummary }
  | { type: "clarify"; data: { options: string[] } }
  | { type: "info" | "error"; data: { title?: string; message: string } }
  | { type: "home_meal" | "meal_logged" | "log_confirm"; data: Record<string, unknown> };
export interface Action { type: "open_camera" | "navigate" | "play_audio"; payload: Record<string, unknown> }
export interface Envelope {
  envelope_version: number; speech_text?: string | null; language_code: string; audio_b64?: string | null;
  transcript?: string | null; cards: Card[]; actions: Action[]; expects_reply: boolean;
  session: Record<string, unknown>;
}
export interface Profile {
  id: string; display_name?: string | null; language_code: string; timezone: string; diet: string;
  allergies: string[]; dislikes: string[]; sex?: string | null; birth_year?: number | null;
  height_cm?: number | null; weight_kg?: number | null; activity_level?: string | null; onboarded: boolean;
}
export interface Goal {
  id: string; type: GoalType; target_kcal: number; target_protein_g: number; target_carbs_g: number;
  target_fat_g: number; target_fiber_g: number;
}
export interface UserContext {
  meal_slot: string; meal_budget: { kcal: number; protein_g: number }; today: Record<string, number>;
  remaining: { kcal: number; protein_g: number }; targets: Targets | null; goal_type: string | null; now_local: string;
}
export interface Me { profile: Profile; goal: Goal | null; context: UserContext; is_anonymous: boolean }
export interface ScanStatus { status: string; progress: number; error?: string | null; recommendation_session_id?: string | null }
