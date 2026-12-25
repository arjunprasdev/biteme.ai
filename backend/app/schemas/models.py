from pydantic import BaseModel, Field


class Profile(BaseModel):
    goal: str = "balanced"                 # weight_loss | high_protein | diabetes_aware | balanced
    diet: str = "any"                      # veg | nonveg | vegan | jain | any
    kcal_target: int = 2000
    protein_target_g: int = 60
    language_code: str = "en-IN"
    allergies: list[str] = Field(default_factory=list)


class Dish(BaseModel):
    id: str
    name: str                              # English / romanised
    name_original: str | None = None       # as printed on the menu
    description: str | None = None
    cooking_method: str | None = None      # tandoor, fried, gravy, steamed...
    likely_ingredients: list[str] = Field(default_factory=list)
    veg: bool | None = None
    price: str | None = None


class NutritionEstimate(BaseModel):
    kcal_low: int
    kcal_high: int
    protein_g: float | None = None
    fat_g: float | None = None
    carbs_g: float | None = None
    source: str                            # "katori:<dish>/<prep>" or "llm_estimate"
    confidence: str = "medium"


class DishRecommendation(BaseModel):
    dish: Dish
    nutrition: NutritionEstimate
    fit_probability: float                 # Prism noul
    protein_level: str | None = None       # Prism score legend
    reason: str | None = None


class MealLog(BaseModel):
    dish_name: str
    portion: float = 1.0
    kcal_low: int
    kcal_high: int
    protein_g: float | None = None


class VoiceTurnResponse(BaseModel):
    transcript: str
    language_code: str | None
    reply_text: str
    reply_language: str
    audio_b64: str | None
    state: str


class WaiterSpeakResponse(BaseModel):
    text_for_waiter: str
    waiter_language: str
    audio_b64: str


class WaiterListenResponse(BaseModel):
    english: str
    for_user: str
    user_language: str
