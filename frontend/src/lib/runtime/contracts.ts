/**
 * BiteMe.ai v3 wire contracts — TypeScript mirror of backend/app/domain/vocab.py and
 * backend/app/domain/contracts.py (docs/CONTRACTS.md §4). Hand-maintained: when the Python
 * contracts change, update this file in the same PR. Legacy v1/v2 UI types live in ../types.ts.
 */

// ---------- vocabularies (app/domain/vocab.py) ----------
export type Provenance =
  | "declared" | "indb" | "usda" | "web_published" | "derived" | "demo" | "estimate" | "user";
export type ResolutionStatus = "provisional" | "final";
export type FoodRole =
  | "main" | "carb_base" | "side" | "accompaniment" | "beverage" | "dessert" | "snack" | "ingredient" | "condiment";
export type VegFlag = "veg" | "nonveg" | "egg" | "unknown";
export type Slot = "breakfast" | "lunch" | "snack" | "dinner";
export type MenuScanStatus =
  | "queued" | "classifying" | "reading" | "extracting" | "reviewing" | "matching" | "ranking"
  | "done" | "partially_done" | "failed";
export type MealLogSource = "manual" | "voice" | "followup" | "reco" | "assistant";
export type TaskKind =
  | "menu_review" | "menu_rank" | "home_reco" | "resolve_dish" | "voice_turn" | "assistant_turn"
  | "log_draft" | "followup_answer" | "precompute_picks" | "nightly_resolve";
export type TaskStatus =
  | "queued" | "running" | "waiting_user" | "succeeded" | "partially_succeeded" | "failed" | "cancelled";
export type StepStatus = "pending" | "running" | "succeeded" | "failed" | "skipped" | "waiting_user";
export type ActionRisk = "read" | "reversible_write" | "confirm_write";
export type ActionChannel = "ui" | "voice" | "assistant";
export type MemoryKind = "stated" | "inferred";
export type MemoryStatus = "active" | "rejected" | "deleted";
export type LocationConsent = "gps" | "ip_only" | "none";
export type MealChannel = "cooked" | "ordered" | "eat_out" | "packaged";
export type Company = "alone" | "family" | "friends" | "guests" | "colleagues";

export const TERMINAL_TASK_STATUSES: readonly TaskStatus[] = ["succeeded", "partially_succeeded", "failed", "cancelled"];

// ---------- 4.1 events ----------
export type EventType =
  | "task.started" | "step.started" | "step.finished" | "step.failed" | "ack" | "tool.started" | "tool.finished"
  | "card" | "text.delta" | "value.upgraded" | "waiting_user" | "task.finished" | "task.failed"
  | "caption.partial" | "caption.final" | "tts.start" | "tts.end" | "barge_in" | "ui.navigate" | "ui.highlight"
  | "voice.ready" | "voice.error" | "voice.trace";

export interface EventEnvelope {
  v: 1;
  task_id: string;
  seq: number;
  type: EventType;
  ts: string;
  data: Record<string, unknown>;
}

// ---------- 4.3 nutrition ----------
export interface Nutrients {
  kcal: number;
  protein_g?: number | null;
  carbs_g?: number | null;
  fat_g?: number | null;
  fibre_g?: number | null;
  sugar_g?: number | null;
  sodium_mg?: number | null;
  sfa_g?: number | null;
}

export interface SourceRef {
  source_id?: number | null;
  title: string;
  url?: string | null;
  attribution?: string | null;
  publisher?: string | null;
}

export interface Nutrition extends Nutrients {
  range?: Record<string, [number, number]> | null;
  provenance: Provenance;
  sources: SourceRef[];
  confidence: number;
  status: ResolutionStatus;
  portion?: string | null;
  resolution_id?: number | null;
}

// ---------- 4.2 cards ----------
export interface SourceChipCard {
  card: "source_chip";
  provenance: Provenance;
  label: string;
  sources: SourceRef[];
  place?: string | null;
}

export interface MealComponent {
  name: string;
  role: FoodRole | string;
  food_id?: number | null;
  nutrition?: Nutrition | null;
}

export interface RecoItemCard {
  card: "reco_item";
  reco_item_id?: string | null;
  title: string;
  tier: "best" | "better" | "good";
  rank: number;
  is_anchor: boolean;
  components: MealComponent[];
  nutrition: Nutrition;
  reasons: string[];
  tweaks: string[];
  source_chip?: SourceChipCard | null;
}

export interface RecoListCard {
  card: "reco_list";
  session_id?: string | null;
  kind: "restaurant" | "home";
  slot?: Slot | null;
  headline: string;
  items: RecoItemCard[];
  excluded: Record<string, unknown>[];
  disclaimers: string[];
}

export interface MenuItemReview {
  menu_item_id?: string | null;
  page_no: number;
  name: string;
  section?: string | null;
  price?: number | null;
  currency?: string | null;
  declared_kcal?: number | null;
  veg_flag?: string | null;
  confidence: Record<string, number>;
  low_confidence_fields: string[];
  description?: string | null;
  source_location?: Record<string, unknown> | null;
}

export interface MenuItemsReviewCard {
  card: "menu_items_review";
  scan_id: string;
  pages: Record<string, unknown>[];
  items: MenuItemReview[];
  provisional: boolean;
}

export interface DaySummaryCard {
  card: "day_summary";
  local_date: string;
  totals: Nutrients;
  targets: Record<string, number>;
  remaining: Record<string, number>;
  meals: Record<string, unknown>[];
}

export interface LogDraftItem {
  name: string;
  servings?: number | null;
  quantity_g?: number | null;
  nutrition?: Nutrition | null;
  [extra: string]: unknown;
}

export interface LogDraftCard {
  card: "log_draft";
  draft_id: string;
  slot?: Slot | null;
  local_date?: string | null;
  items: LogDraftItem[];
}

export interface FollowupCard {
  card: "followup";
  reminder_id: string;
  prompt: string;
  chosen?: Record<string, unknown> | null;
  choices: Record<string, unknown>[];
}

export interface UndoCard {
  card: "undo";
  action_id: string;
  label: string;
  expires_at: string;
}

export interface ConfirmCard {
  card: "confirm";
  task_id: string;
  action: string;
  prompt: string;
  args: Record<string, unknown>;
}

export type Card =
  | RecoItemCard | RecoListCard | MenuItemsReviewCard | DaySummaryCard | LogDraftCard
  | FollowupCard | SourceChipCard | UndoCard | ConfirmCard;

// ---------- runtime responses (app/api/v3/tasks.py, actions.py) ----------
export interface TaskSummary {
  task_id: string;
  kind: TaskKind;
  status: TaskStatus;
  cursor: number | null;
  step: { no: number; name: string; status: StepStatus } | null;
  error: Record<string, unknown> | null;
  updated_at: string;
  last_seq: number;
  waiting?: Record<string, unknown> | null;
  result?: Record<string, unknown> | null;
}

export interface ActionResponse<R = Record<string, unknown>> {
  name: string;
  risk: ActionRisk;
  action_id?: string | null;
  result: R;
  undo?: UndoCard | null;
  replayed?: boolean;
}
