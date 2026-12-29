"""BiteMe.ai shared vocabularies (Phase B1).

Every enum here mirrors a CHECK constraint in supabase/migrations/*.sql. The test
tests/test_vocab_constraints.py parses the migrations and fails if any value set drifts.

`app.domain.models` must re-export Provenance from here (single source of truth):
    from app.domain.vocab import Provenance  # noqa: F401  (re-export, B1)
"""
from __future__ import annotations

from enum import StrEnum


# ---------- nutrition provenance & sources ----------
class Provenance(StrEnum):
    declared = "declared"            # printed on the menu/label (kcal); other nutrients may be scaled
    indb = "indb"                    # Indian Nutrient Databank recipe/ingredient
    usda = "usda"                    # USDA FoodData Central (Foundation, SR Legacy, FNDDS, Branded)
    web_published = "web_published"  # brand/chain page with published values (cited URL)
    derived = "derived"              # AI-drafted recipe, numbers computed by code from ingredient tables
    demo = "demo"                    # seeded sample value
    estimate = "estimate"            # last-resort labelled estimate
    user = "user"                    # entered by the user


class FoodSource(StrEnum):
    indb = "indb"
    usda = "usda"
    web_published = "web_published"
    derived = "derived"
    demo = "demo"
    estimate = "estimate"
    user = "user"


class NutrientSourceKind(StrEnum):
    dataset = "dataset"
    web_page = "web_page"
    menu = "menu"
    brand_label = "brand_label"
    user = "user"


class LicenceStatus(StrEnum):
    verified = "verified"
    pending = "pending"
    restricted = "restricted"


class RecipeOrigin(StrEnum):
    indb = "indb"
    fndds = "fndds"
    derived = "derived"
    user = "user"


class RecipeStatus(StrEnum):
    active = "active"
    superseded = "superseded"
    rejected = "rejected"


class ResolutionStatus(StrEnum):
    provisional = "provisional"
    final = "final"


class FoodRole(StrEnum):
    main = "main"
    carb_base = "carb_base"
    side = "side"
    accompaniment = "accompaniment"
    beverage = "beverage"
    dessert = "dessert"
    snack = "snack"
    ingredient = "ingredient"
    condiment = "condiment"


class VegFlag(StrEnum):
    veg = "veg"
    nonveg = "nonveg"
    egg = "egg"
    unknown = "unknown"


class EmbeddingEntity(StrEnum):
    food = "food"
    ingredient = "ingredient"
    product = "product"
    memory = "memory"


class TrustedDomainCategory(StrEnum):
    brand = "brand"
    chain_menu = "chain_menu"
    public_database = "public_database"
    authority = "authority"
    recipe_publisher = "recipe_publisher"


# ---------- menu & logging ----------
class MenuScanStatus(StrEnum):
    queued = "queued"
    classifying = "classifying"
    reading = "reading"
    extracting = "extracting"
    reviewing = "reviewing"
    matching = "matching"
    ranking = "ranking"
    done = "done"
    partially_done = "partially_done"
    failed = "failed"


class MealLogSource(StrEnum):
    manual = "manual"
    voice = "voice"
    followup = "followup"
    reco = "reco"
    assistant = "assistant"


# ---------- durable tasks ----------
class TaskKind(StrEnum):
    menu_review = "menu_review"
    menu_rank = "menu_rank"
    home_reco = "home_reco"
    resolve_dish = "resolve_dish"
    voice_turn = "voice_turn"
    assistant_turn = "assistant_turn"
    log_draft = "log_draft"
    followup_answer = "followup_answer"
    precompute_picks = "precompute_picks"
    nightly_resolve = "nightly_resolve"


class TaskStatus(StrEnum):
    queued = "queued"
    running = "running"
    waiting_user = "waiting_user"
    succeeded = "succeeded"
    partially_succeeded = "partially_succeeded"
    failed = "failed"
    cancelled = "cancelled"


TERMINAL_TASK_STATUSES = frozenset({TaskStatus.succeeded, TaskStatus.partially_succeeded,
                                    TaskStatus.failed, TaskStatus.cancelled})


class StepStatus(StrEnum):
    pending = "pending"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    skipped = "skipped"
    waiting_user = "waiting_user"


class OutboxKind(StrEnum):
    push = "push"
    agent_call = "agent_call"
    analytics = "analytics"
    reminder_schedule = "reminder_schedule"
    webhook = "webhook"


class OutboxStatus(StrEnum):
    pending = "pending"
    sending = "sending"
    sent = "sent"
    failed = "failed"
    dead = "dead"


# ---------- actions ----------
class ActionRisk(StrEnum):
    read = "read"
    reversible_write = "reversible_write"
    confirm_write = "confirm_write"    # irreversible deletion ONLY


class ActionChannel(StrEnum):
    ui = "ui"
    voice = "voice"
    assistant = "assistant"
    system = "system"


# ---------- memory ----------
class ConversationChannel(StrEnum):
    voice = "voice"
    text = "text"


class InteractionRole(StrEnum):
    user = "user"
    assistant = "assistant"
    tool = "tool"
    system = "system"


class MemoryKind(StrEnum):
    stated = "stated"
    inferred = "inferred"


class MemoryStatus(StrEnum):
    active = "active"
    rejected = "rejected"
    deleted = "deleted"


# ---------- context & location ----------
class LocationConsent(StrEnum):
    gps = "gps"
    ip_only = "ip_only"
    none = "none"


class LocationSource(StrEnum):
    gps = "gps"
    ip = "ip"
    profile = "profile"


class Daypart(StrEnum):
    early_morning = "early_morning"
    morning = "morning"
    midday = "midday"
    afternoon = "afternoon"
    evening = "evening"
    late_night = "late_night"


class DayType(StrEnum):
    weekday = "weekday"
    weekend = "weekend"
    festival = "festival"


class Season(StrEnum):
    summer = "summer"
    monsoon = "monsoon"
    post_monsoon = "post_monsoon"
    winter = "winter"


class MealChannel(StrEnum):
    cooked = "cooked"
    ordered = "ordered"
    eat_out = "eat_out"
    packaged = "packaged"


class Company(StrEnum):
    alone = "alone"
    family = "family"
    friends = "friends"
    guests = "guests"
    colleagues = "colleagues"


class PreferenceSubject(StrEnum):
    family = "family"
    food = "food"


class Slot(StrEnum):
    breakfast = "breakfast"
    lunch = "lunch"
    snack = "snack"
    dinner = "dinner"


# (table, column) -> enum. Used by the constraint drift test and by repos for validation.
class ResearchKind(StrEnum):
    """B6: what the research agent submitted — a recipe computed by code, or a published panel verified by code."""
    derived = "derived"
    web_published = "web_published"


class ResearchOutcome(StrEnum):
    accepted = "accepted"
    rejected = "rejected"


DB_CHECKS: dict[tuple[str, str], type[StrEnum]] = {
    ("menu_items", "provenance"): Provenance,
    ("reco_items", "provenance"): Provenance,
    ("meal_log_items", "provenance"): Provenance,
    ("nutrition_resolutions", "provenance"): Provenance,
    ("foods", "source"): FoodSource,
    ("foods", "role"): FoodRole,
    ("menu_scans", "status"): MenuScanStatus,
    ("menu_items", "veg_flag"): VegFlag,
    ("meal_logs", "source"): MealLogSource,
    ("meal_logs", "daypart"): Daypart,
    ("meal_logs", "day_type"): DayType,
    ("meal_logs", "season"): Season,
    ("meal_logs", "channel"): MealChannel,
    ("meal_logs", "company"): Company,
    ("home_picks_cache", "slot"): Slot,
    ("ai_tasks", "kind"): TaskKind,
    ("ai_tasks", "status"): TaskStatus,
    ("ai_task_steps", "status"): StepStatus,
    ("outbox", "kind"): OutboxKind,
    ("outbox", "status"): OutboxStatus,
    ("action_log", "risk"): ActionRisk,
    ("action_log", "channel"): ActionChannel,
    ("conversation_state", "channel"): ConversationChannel,
    ("interaction_log", "role"): InteractionRole,
    ("user_memory", "kind"): MemoryKind,
    ("user_memory", "status"): MemoryStatus,
    ("nutrient_sources", "kind"): NutrientSourceKind,
    ("nutrient_sources", "licence_status"): LicenceStatus,
    ("recipes", "origin"): RecipeOrigin,
    ("recipes", "status"): RecipeStatus,
    ("nutrition_resolutions", "status"): ResolutionStatus,
    ("food_embeddings", "entity_type"): EmbeddingEntity,
    ("trusted_domains", "category"): TrustedDomainCategory,
    ("profiles", "location_consent"): LocationConsent,
    ("user_locations", "source"): LocationSource,
    ("preference_stats", "subject_type"): PreferenceSubject,
    ("research_submissions", "kind"): ResearchKind,          # B6 (011)
    ("research_submissions", "outcome"): ResearchOutcome,    # B6 (011)
}
