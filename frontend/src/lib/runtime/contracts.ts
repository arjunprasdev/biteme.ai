// Wire types mirrored from backend domain contracts; legacy UI types remain separate.
export type Provenance = 'declared' | 'indb' | 'usda' | 'web_published' | 'derived' | 'demo' | 'estimate' | 'user';
export type FoodSource = 'indb' | 'usda' | 'web_published' | 'derived' | 'demo' | 'estimate' | 'user';
export type NutrientSourceKind = 'dataset' | 'web_page' | 'menu' | 'brand_label' | 'user';
export type LicenceStatus = 'verified' | 'pending' | 'restricted';
export type RecipeOrigin = 'indb' | 'fndds' | 'derived' | 'user';
export type RecipeStatus = 'active' | 'superseded' | 'rejected';
export type ResolutionStatus = 'provisional' | 'final';
export type FoodRole = 'main' | 'carb_base' | 'side' | 'accompaniment' | 'beverage' | 'dessert' | 'snack' | 'ingredient' | 'condiment';
export type VegFlag = 'veg' | 'nonveg' | 'egg' | 'unknown';
export type EmbeddingEntity = 'food' | 'ingredient' | 'product' | 'memory';
export type TrustedDomainCategory = 'brand' | 'chain_menu' | 'public_database' | 'authority' | 'recipe_publisher';
export type MenuScanStatus = 'queued' | 'classifying' | 'reading' | 'extracting' | 'reviewing' | 'matching' | 'ranking' | 'done' | 'partially_done' | 'failed';
export type MealLogSource = 'manual' | 'voice' | 'followup' | 'reco' | 'assistant';
export type TaskKind = 'menu_review' | 'menu_rank' | 'home_reco' | 'resolve_dish' | 'voice_turn' | 'assistant_turn' | 'log_draft' | 'followup_answer' | 'precompute_picks' | 'nightly_resolve';
export type TaskStatus = 'queued' | 'running' | 'waiting_user' | 'succeeded' | 'partially_succeeded' | 'failed' | 'cancelled';
export type StepStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'skipped' | 'waiting_user';
export type OutboxKind = 'push' | 'agent_call' | 'analytics' | 'reminder_schedule' | 'webhook';
export type OutboxStatus = 'pending' | 'sending' | 'sent' | 'failed' | 'dead';
export type ActionRisk = 'read' | 'reversible_write' | 'confirm_write';
export type ActionChannel = 'ui' | 'voice' | 'assistant' | 'system';
export type ConversationChannel = 'voice' | 'text';
export type InteractionRole = 'user' | 'assistant' | 'tool' | 'system';
export type MemoryKind = 'stated' | 'inferred';
export type MemoryStatus = 'active' | 'rejected' | 'deleted';
export type LocationConsent = 'gps' | 'ip_only' | 'none';
export type LocationSource = 'gps' | 'ip' | 'profile';
export type Daypart = 'early_morning' | 'morning' | 'midday' | 'afternoon' | 'evening' | 'late_night';
export type DayType = 'weekday' | 'weekend' | 'festival';
export type Season = 'summer' | 'monsoon' | 'post_monsoon' | 'winter';
export type MealChannel = 'cooked' | 'ordered' | 'eat_out' | 'packaged';
export type Company = 'alone' | 'family' | 'friends' | 'guests' | 'colleagues';
export type PreferenceSubject = 'family' | 'food';
export type Slot = 'breakfast' | 'lunch' | 'snack' | 'dinner';
export type ResearchKind = 'derived' | 'web_published';
export type ResearchOutcome = 'accepted' | 'rejected';
export type EventType = 'task.started' | 'step.started' | 'step.finished' | 'step.failed' | 'ack' | 'tool.started' | 'tool.finished' | 'card' | 'text.delta' | 'value.upgraded' | 'waiting_user' | 'task.finished' | 'task.failed' | 'caption.partial' | 'caption.final' | 'tts.start' | 'tts.end' | 'barge_in' | 'ui.navigate' | 'ui.highlight' | 'voice.ready' | 'voice.error' | 'voice.trace';
export interface EventEnvelope { v: 1; task_id: string; seq: number; type: EventType; ts: string; data: Record<string, unknown> }
export interface TaskSummary { task_id: string; kind: TaskKind; status: TaskStatus; cursor: unknown; step: {no: number; name: string; status: StepStatus} | null; error: unknown; updated_at: string; last_seq: number; waiting?: unknown; result?: unknown }
export interface UndoCard { card: "undo"; action_id: string; label: string; expires_at: string }
export interface ActionResponse<T = Record<string, unknown>> { name: string; risk: ActionRisk; action_id: string | null; result: T; undo: UndoCard | null; replayed: boolean }
export interface SourceRef { source_id?: number | null; title: string; url?: string | null; attribution?: string | null; publisher?: string | null }
export interface Nutrition { kcal: number; protein_g?: number | null; carbs_g?: number | null; fat_g?: number | null; fibre_g?: number | null; sugar_g?: number | null; sodium_mg?: number | null; sfa_g?: number | null; range?: Record<string, [number, number]> | null; provenance: Provenance; sources: SourceRef[]; confidence: number; status: ResolutionStatus; portion?: string | null; resolution_id?: number | null }

export interface Nutrients {
  kcal: number;
  protein_g: number | null;
  carbs_g: number | null;
  fat_g: number | null;
  fibre_g: number | null;
  sugar_g: number | null;
  sodium_mg: number | null;
  sfa_g: number | null;
}

export interface Component {
  name: string;
  role: string;
  food_id: number | null;
  nutrition: Nutrition | null;
}

export interface RecoItemCard {
  card: 'reco_item';
  reco_item_id: string | null;
  title: string;
  tier: 'best' | 'better' | 'good';
  rank: number;
  is_anchor: boolean;
  components: Array<Component>;
  nutrition: Nutrition;
  reasons: Array<string>;
  tweaks: Array<string>;
  source_chip: 'SourceChipCard | None';
}

export interface RecoListCard {
  card: 'reco_list';
  session_id: string | null;
  kind: 'restaurant' | 'home';
  slot: Slot | null;
  headline: string;
  items: Array<RecoItemCard>;
  excluded: Array<Record<string, unknown>>;
  disclaimers: Array<string>;
}

export interface MenuItemReview {
  menu_item_id: string | null;
  page_no: number;
  name: string;
  section: string | null;
  price: number | null;
  currency: string | null;
  declared_kcal: number | null;
  veg_flag: string | null;
  confidence: Record<string, number>;
  low_confidence_fields: Array<string>;
  description: string | null;
  source_location: Record<string, unknown> | null;
}

export interface MenuItemsReviewCard {
  card: 'menu_items_review';
  scan_id: string;
  pages: Array<Record<string, unknown>>;
  items: Array<MenuItemReview>;
  provisional: boolean;
}

export interface DaySummaryCard {
  card: 'day_summary';
  local_date: string;
  totals: Nutrients;
  targets: Record<string, number>;
  remaining: Record<string, number>;
  meals: Array<Record<string, unknown>>;
}

export interface LogDraftCard {
  card: 'log_draft';
  draft_id: string;
  slot: Slot | null;
  local_date: string | null;
  items: Array<Record<string, unknown>>;
}

export interface FollowupCard {
  card: 'followup';
  reminder_id: string;
  prompt: string;
  chosen: Record<string, unknown> | null;
  choices: Array<Record<string, unknown>>;
}

export interface SourceChipCard {
  card: 'source_chip';
  provenance: Provenance;
  label: string;
  sources: Array<SourceRef>;
  place: string | null;
}

export interface ConfirmCard {
  card: 'confirm';
  task_id: string;
  action: string;
  prompt: string;
  args: Record<string, unknown>;
}
export type Card = RecoItemCard | RecoListCard | MenuItemsReviewCard | DaySummaryCard | LogDraftCard | FollowupCard | SourceChipCard | UndoCard | ConfirmCard;
