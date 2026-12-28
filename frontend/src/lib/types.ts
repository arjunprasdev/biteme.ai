export type Slot = "breakfast" | "lunch" | "snack" | "dinner";
export type Tier = "best" | "better" | "good";
export type Provenance = "declared" | "indb" | "usda" | "web_published" | "derived" | "demo" | "estimate" | "user";
export type GoalType =
  "lose_weight" | "gain_muscle" | "maintain" | "manage_diabetes" | "heart_health" | "eat_balanced";
export type DietPref = "veg" | "eggetarian" | "nonveg" | "vegan" | "jain";

export interface Nutrition {
  kcal: number;
  protein_g: number;
  carbs_g: number;
  fat_g: number;
  fibre_g: number;
  sugar_g: number;
  sodium_mg: number;
  sfa_g: number;
}

export interface RecoItem {
  matched_name?: string | null;
  id: string | null;
  tier: Tier;
  rank: number;
  name: string;
  food_id: number | null;
  menu_item_id: string | null;
  nutrition: Nutrition;
  provenance: Provenance;
  confidence: number;
  serving_desc: string | null;
  reasons: string[];
  tweaks: string[];
  score: number;
  price: number | null;
}

export interface Envelope {
  kind: "restaurant" | "home";
  session_id: string | null;
  headline: string;
  summary: string;
  tiers: Record<Tier, RecoItem[]>;
  excluded: { name: string; reason: string }[];
  context: {
    preview_id?: string;
    remaining?: Partial<Nutrition>;
    meal_budget_kcal?: number;
    slot?: Slot;
    goal_type?: GoalType;
    nudges?: string[];
    habit_confidence?: string;
    requested?: string[];
  };
  followup: { reminder_id: string; due_at: string } | null;
  disclaimers: string[];
}

export interface Profile {
  cuisines?: string[];
  avoided_foods?: string[];
  meal_times?: Partial<Record<Slot, string>>;
  user_id: string;
  display_name: string | null;
  sex: "female" | "male" | "other" | null;
  birth_year: number | null;
  height_cm: number | null;
  weight_kg: number | null;
  activity_level: "sedentary" | "light" | "moderate" | "active";
  diet_pref: DietPref;
  allergies: string[];
  conditions: string[];
  region_state: string | null;
  preferred_language: string;
  timezone: string;
  quiet_start: string;
  quiet_end: string;
  onboarded: boolean;
}

export interface Targets {
  kcal: number;
  protein_g: number;
  carbs_g: number;
  fat_g: number;
  fibre_g: number;
  sugar_g: number;
  sodium_mg: number;
}
export interface Me {
  user_id: string;
  profile: Profile | null;
  goal: { id: string; type: GoalType; targets: Targets } | null;
  push_public_key: string | null;
}

export interface MealItem {
  id?: string;
  name: string;
  food_id: number | null;
  reco_item_id?: string | null;
  servings: number;
  quantity_g: number | null;
  nutrition: Nutrition;
  provenance: Provenance;
  confidence: number;
  tags?: string[];
}
export interface Meal {
  id: string;
  eaten_at: string;
  local_date?: string;
  slot: Slot;
  location: string;
  source: string;
  items: MealItem[];
  totals: Nutrition;
}

export interface MenuLine {
  name: string;
  price?: number | null;
  declared_kcal?: number | null;
  section?: string | null;
  description?: string | null;
  matched?: boolean;
}
export interface Insight {
  meal_ids?: string[];
  accurate?: boolean | null;
  id: string;
  tone: "info" | "focus" | "win";
  text: string;
  nudge: string | null;
  evidence: number;
}
export interface FollowupView {
  chosen_name?: string | null;
  chosen_id?: string | null;
  id: string;
  status: string;
  due_at: string;
  title: string;
  body: string;
  reco_kind: "restaurant" | "home";
  slot: Slot;
  top_names: string[];
  session_id: string | null;
}
export interface FollowupDetail extends FollowupView {
  choices: {
    id: string;
    tier: Tier;
    rank: number;
    name: string;
    food_id: number | null;
    nutrition: Nutrition;
    provenance: Provenance;
    confidence: number;
    serving_desc: string | null;
    serving_g?: number | null;
  }[];
  answerable: boolean;
}

export interface Today {
  date: string;
  goal_type: GoalType;
  targets: Targets;
  consumed: Nutrition;
  remaining: Partial<Nutrition>;
  current_slot: Slot;
  meal_budget_kcal: number;
  meals_by_slot: Record<Slot, Meal[]>;
  pending_followups: FollowupView[];
  next_followup_at: string | null;
  habit: { confidence: "cold" | "warming" | "established"; streak_days: number; insights: Insight[] };
}

export interface ParsedItem {
  name: string;
  matched_name: string | null;
  food_id: number | null;
  servings: number;
  quantity_g: number | null;
  serving_desc: string | null;
  nutrition: Nutrition;
  provenance: Provenance;
  confidence: number;
}

export type VoiceCard =
  | { type: "reco"; envelope: Envelope }
  | { type: "log_confirm"; slot: Slot | null; items: ParsedItem[] }
  | { type: "intake"; today: Today }
  | { type: "action"; action: "open_scan" };

export interface VoiceTurn {
  transcript: string;
  transcript_en?: string;
  reply_language?: string;
  language: string;
  intent: string | null;
  reply_text: string;
  reply_text_en?: string;
  card: VoiceCard | null;
  audio_b64: string | null;
  audio_mime?: string;
}

export interface ScanStatus {
  id: string;
  status: "queued" | "reading" | "matching" | "ranking" | "done" | "failed";
  error: string | null;
  envelope: Envelope | null;
  restaurant_name: string | null;
}
export interface HabitProfile {
  stats: Record<string, unknown>;
  insights: Insight[];
}
