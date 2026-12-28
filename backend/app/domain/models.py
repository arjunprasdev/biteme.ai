"""Shared domain contracts. The response *envelope* is the single shape every recommendation
surface (restaurant, home, voice card) renders, so the frontend has exactly one card renderer.

Every Literal below that mirrors a database `check (... in (...))` list must equal it exactly;
tests/test_domain_enums.py parses supabase/migrations and fails on any drift. docs/CONTRACTS.md §2 lists them."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

# ---------- v1 vocabularies (001-005) ----------
GoalType = Literal["lose_weight", "gain_muscle", "maintain", "manage_diabetes", "heart_health", "eat_balanced"]
DietPref = Literal["veg", "eggetarian", "nonveg", "vegan", "jain"]
Sex = Literal["female", "male", "other"]
ActivityLevel = Literal["sedentary", "light", "moderate", "active"]
Slot = Literal["breakfast", "lunch", "snack", "dinner"]
Tier = Literal["best", "better", "good"]
RecoKind = Literal["restaurant", "home"]
MealLocation = Literal["restaurant", "home", "other"]
ReminderKind = Literal["meal_followup", "log_nudge"]
ReminderStatus = Literal["scheduled", "sending", "sent", "answered", "dismissed", "expired", "cancelled", "failed"]

# ---------- nutrition provenance and food sources (006 widens v1) ----------
Provenance = Literal["declared", "indb", "usda", "web_published", "derived", "demo", "estimate", "user"]
FoodSource = Literal["indb", "usda", "web_published", "derived", "demo", "estimate", "user"]
MenuScanStatus = Literal["queued", "classifying", "reading", "extracting", "reviewing", "matching", "ranking",
                         "done", "partially_done", "failed"]
MealLogSource = Literal["manual", "voice", "followup", "reco", "assistant"]

# ---------- durable AI tasks, outbox, actions, memory (006) ----------
TaskKind = Literal["menu_review", "menu_rank", "home_reco", "resolve_dish", "voice_turn", "assistant_turn",
                   "log_draft", "followup_answer", "precompute_picks", "nightly_resolve"]
TaskStatus = Literal["queued", "running", "waiting_user", "succeeded", "partially_succeeded", "failed", "cancelled"]
StepStatus = Literal["pending", "running", "succeeded", "failed", "skipped", "waiting_user"]
OutboxKind = Literal["push", "agent_call", "analytics", "reminder_schedule", "webhook"]
OutboxStatus = Literal["pending", "sending", "sent", "failed", "dead"]
ActionRisk = Literal["read", "reversible_write", "confirm_write"]
ActionChannel = Literal["ui", "voice", "assistant", "system"]
ConversationChannel = Literal["voice", "text"]
InteractionRole = Literal["user", "assistant", "tool", "system"]
MemoryKind = Literal["stated", "inferred"]
MemoryStatus = Literal["active", "rejected", "deleted"]

# ---------- food knowledge graph (007) ----------
SourceKind = Literal["dataset", "web_page", "menu", "brand_label", "user"]
LicenceStatus = Literal["verified", "pending", "restricted"]
DishRole = Literal["main", "carb_base", "side", "accompaniment", "beverage", "dessert", "snack", "ingredient",
                   "condiment"]
RecipeOrigin = Literal["indb", "fndds", "derived", "user"]
RecipeStatus = Literal["active", "superseded", "rejected"]
ResolutionStatus = Literal["provisional", "final"]
VegFlag = Literal["veg", "nonveg", "egg", "unknown"]
EmbeddingEntity = Literal["food", "ingredient", "product", "memory"]
TrustedDomainCategory = Literal["brand", "chain_menu", "public_database", "authority", "recipe_publisher"]

# ---------- location and meal context (008) ----------
LocationConsent = Literal["gps", "ip_only", "none"]
LocationSource = Literal["gps", "ip", "profile"]
Daypart = Literal["early_morning", "morning", "midday", "afternoon", "evening", "late_night"]
DayType = Literal["weekday", "weekend", "festival"]
Season = Literal["summer", "monsoon", "post_monsoon", "winter"]
MealChannel = Literal["cooked", "ordered", "eat_out", "packaged"]
MealCompany = Literal["alone", "family", "friends", "guests", "colleagues"]
PreferenceSubject = Literal["family", "food"]

# ---------- streaming contracts (docs/CONTRACTS.md §3-§4; not stored in check constraints) ----------
TaskEventType = Literal["task.started", "step.started", "step.finished", "step.failed", "ack", "tool.started",
                        "tool.finished", "card", "text.delta", "value.upgraded", "waiting_user", "task.finished",
                        "task.failed"]
VoiceEventType = Literal["caption.partial", "caption.final", "tts.start", "tts.end", "barge_in", "ui.navigate",
                         "ui.highlight"]
CardType = Literal["reco_list", "reco_item", "menu_items_review", "day_summary", "log_draft", "followup",
                   "source_chip", "undo"]

NUTRIENTS = ("kcal", "protein_g", "carbs_g", "fat_g", "fibre_g", "sugar_g", "sodium_mg", "sfa_g")


class Nutrition(BaseModel):
    kcal: float = 0
    protein_g: float = 0
    carbs_g: float = 0
    fat_g: float = 0
    fibre_g: float = 0
    sugar_g: float = 0
    sodium_mg: float = 0
    sfa_g: float = 0

    def scaled(self, f: float) -> "Nutrition":
        return Nutrition(**{k: round(getattr(self, k) * f, 1) for k in NUTRIENTS})

    def __add__(self, o: "Nutrition") -> "Nutrition":
        return Nutrition(**{k: round(getattr(self, k) + getattr(o, k), 1) for k in NUTRIENTS})


class Targets(BaseModel):
    kcal: float
    protein_g: float
    carbs_g: float
    fat_g: float
    fibre_g: float = 30
    sugar_g: float = 25
    sodium_mg: float = 2000


class Profile(BaseModel):
    user_id: str
    display_name: str | None = None
    sex: Sex | None = None
    birth_year: int | None = None
    height_cm: float | None = None
    weight_kg: float | None = None
    activity_level: ActivityLevel = "light"
    diet_pref: DietPref = "veg"
    allergies: list[str] = []
    conditions: list[str] = []
    region_state: str | None = None
    preferred_language: str = "en-IN"
    timezone: str = "Asia/Kolkata"
    quiet_start: str = "22:00"
    quiet_end: str = "07:30"
    onboarded: bool = False


class Goal(BaseModel):
    id: str | None = None
    type: GoalType = "eat_balanced"
    targets: Targets | None = None
    started_at: datetime | None = None


class Candidate(BaseModel):
    """Anything that can be ranked: a menu item, a home dish, a parsed meal item."""
    matched_name: str | None = None
    ref: str                      # stable key within a request (menu_item id / food id / temp)
    name: str
    food_id: int | None = None
    menu_item_id: str | None = None
    serving_desc: str | None = None
    serving_g: float | None = None
    nutrition: Nutrition          # per serving as offered
    provenance: Provenance
    confidence: float = 0.7       # 0..1 confidence in the nutrition numbers
    diet: DietPref | None = None
    likely_ingredients: list[str] = []  # Model estimates; used to flag potential conflicts, never proof of safety.
    tags: list[str] = []          # fried, sweet, grilled, steamed, creamy, ...
    category: str | None = None
    price: float | None = None
    section: str | None = None


class RecoItem(BaseModel):
    matched_name: str | None = None
    id: str | None = None
    tier: Tier
    rank: int
    name: str
    food_id: int | None = None
    menu_item_id: str | None = None
    nutrition: Nutrition
    provenance: Provenance
    confidence: float
    serving_desc: str | None = None
    reasons: list[str] = []
    tweaks: list[str] = []        # "ask for less oil", "half rice"
    score: float = 0
    price: float | None = None


def empty_tiers() -> dict[str, list[RecoItem]]:
    return {"best": [], "better": [], "good": []}


class Envelope(BaseModel):
    """Single response contract for every recommendation surface."""
    kind: RecoKind
    session_id: str | None = None
    headline: str
    summary: str
    tiers: dict[str, list[RecoItem]] = Field(default_factory=empty_tiers)
    excluded: list[dict] = []     # [{name, reason}] hard-filtered items, shown collapsed
    context: dict = {}            # remaining budget, goal, habit nudges used
    followup: dict | None = None  # {reminder_id, due_at}
    disclaimers: list[str] = []


class MealItemIn(BaseModel):
    name: str
    food_id: int | None = None
    reco_item_id: str | None = None
    servings: float = 1
    quantity_g: float | None = None
    nutrition: Nutrition                 # for the logged quantity
    provenance: Provenance = "user"
    confidence: float = 0.7


class MealLogIn(BaseModel):
    slot: Slot
    eaten_at: datetime | None = None
    local_date: date | None = None
    location: MealLocation = "home"
    source: MealLogSource = "manual"
    reco_session_id: str | None = None
    reminder_id: str | None = None
    note: str | None = None
    items: list[MealItemIn] = Field(min_length=1, max_length=20)


class ParsedItem(BaseModel):
    name: str
    matched_name: str | None = None
    food_id: int | None = None
    servings: float = 1
    quantity_g: float | None = None
    serving_desc: str | None = None
    nutrition: Nutrition
    provenance: Provenance
    confidence: float
    alternatives: list[dict] = []


# ---------- v3.1 contracts (docs/CONTRACTS.md §3 and §5) ----------
class SourceRef(BaseModel):
    """One source behind a number; the UI shows `attribution` (or title) and links `url`."""
    source_id: int | None = None          # nutrient_sources.id
    kind: SourceKind = "dataset"
    title: str | None = None
    url: str | None = None
    attribution: str | None = None


class NutritionFacts(Nutrition):
    """The nutrition object: per-portion point values plus where they came from. Code computes every number."""
    range: dict[str, tuple[float, float]] | None = None   # nutrient -> (low, high); None = point value only
    provenance: Provenance
    sources: list[SourceRef] = []
    confidence: float = Field(default=0.7, ge=0, le=1)
    status: ResolutionStatus = "final"                    # provisional values upgrade in place (value.upgraded)


class TaskEvent(BaseModel):
    """Envelope of every task/voice stream event; `seq` is the SSE id (Last-Event-ID replay)."""
    v: Literal[1] = 1
    task_id: str
    seq: int = Field(ge=1)
    type: TaskEventType | VoiceEventType
    ts: datetime
    data: dict = {}