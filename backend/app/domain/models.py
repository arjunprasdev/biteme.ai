"""Shared domain contracts. The response *envelope* is the single shape every recommendation
surface (restaurant, home, voice card) renders, so the frontend has exactly one card renderer."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

GoalType = Literal["lose_weight", "gain_muscle", "maintain", "manage_diabetes", "heart_health", "eat_balanced"]
DietPref = Literal["veg", "eggetarian", "nonveg", "vegan", "jain"]
Slot = Literal["breakfast", "lunch", "snack", "dinner"]
Tier = Literal["best", "better", "good"]
Provenance = Literal["declared", "indb", "demo", "estimate", "user"]
RecoKind = Literal["restaurant", "home"]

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
    sex: Literal["female", "male", "other"] | None = None
    birth_year: int | None = None
    height_cm: float | None = None
    weight_kg: float | None = None
    activity_level: Literal["sedentary", "light", "moderate", "active"] = "light"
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
    location: Literal["restaurant", "home", "other"] = "home"
    source: Literal["manual", "voice", "followup", "reco"] = "manual"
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
