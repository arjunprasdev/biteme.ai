"""Contracts shared with the frontend (mirrored in frontend/src/lib/types.ts)."""
from typing import Any, Literal

from pydantic import BaseModel, Field

Diet = Literal["any", "veg", "nonveg", "vegan", "jain", "eggetarian"]
GoalType = Literal["weight_loss", "muscle_gain", "maintain", "diabetes_aware", "high_protein"]
Tier = Literal["declared", "reference", "estimated", "user"]
Bucket = Literal["best", "better", "good", "others", "excluded"]


class ProfileUpdate(BaseModel):
    display_name: str | None = None
    language_code: str | None = None
    timezone: str | None = None
    diet: Diet | None = None
    allergies: list[str] | None = None
    dislikes: list[str] | None = None
    sex: Literal["male", "female", "other"] | None = None
    birth_year: int | None = Field(default=None, ge=1900, le=2008)  # 18+ gate
    height_cm: float | None = Field(default=None, ge=100, le=250)
    weight_kg: float | None = Field(default=None, ge=30, le=300)
    activity_level: Literal["sedentary", "light", "moderate", "active", "very_active"] | None = None
    onboarded: bool | None = None


class Targets(BaseModel):
    kcal: int
    protein_g: int
    carbs_g: int
    fat_g: int
    fiber_g: int = 30


class GoalCreate(BaseModel):
    type: GoalType
    targets: Targets | None = None  # None -> computed from profile


class Nutrition(BaseModel):
    kcal_low: int
    kcal_high: int
    protein_g: float | None = None
    carbs_g: float | None = None
    fat_g: float | None = None
    fiber_g: float | None = None
    tier: Tier
    source_ref: str | None = None
    serving_desc: str | None = None

    @property
    def kcal_mid(self) -> float:
        return (self.kcal_low + self.kcal_high) / 2


class RankedItem(BaseModel):
    id: str
    name: str
    name_original: str | None = None
    description: str | None = None
    price: str | None = None
    veg: bool | None = None
    bucket: Bucket
    score: float
    breakdown: dict[str, float] = {}
    nutrition: Nutrition
    reason: str | None = None
    adjustments: list[str] = []
    excluded_reason: str | None = None


class RecommendationCardData(BaseModel):
    session_id: str
    kind: Literal["restaurant", "home"]
    restaurant_name: str | None = None
    meal_slot: str
    meal_budget_kcal: int
    best: list[RankedItem] = []
    better: list[RankedItem] = []
    good: list[RankedItem] = []
    others: list[RankedItem] = []
    excluded: list[RankedItem] = []
    relative_best: bool = False
    total_items: int = 0


class Card(BaseModel):
    type: Literal["recommendation", "home_meal", "intake_summary", "meal_logged", "log_confirm",
                  "clarify", "info", "error"]
    data: dict[str, Any]


class Action(BaseModel):
    type: Literal["open_camera", "navigate", "play_audio"]
    payload: dict[str, Any] = {}


class Envelope(BaseModel):
    envelope_version: int = 1
    speech_text: str | None = None
    language_code: str = "en-IN"
    audio_b64: str | None = None
    transcript: str | None = None
    cards: list[Card] = []
    actions: list[Action] = []
    expects_reply: bool = False
    session: dict[str, Any] = {}


class UserContext(BaseModel):
    user_id: str
    now_local: str
    language_code: str
    diet: str
    allergies: list[str]
    dislikes: list[str]
    goal_type: str | None
    targets: Targets | None
    today: dict[str, float]
    remaining: dict[str, float]
    meal_slot: str
    meal_budget: dict[str, float]
    habits: dict[str, Any]
