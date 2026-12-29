"""BiteMe.ai wire contracts (Phase B1) — the Python mirror of docs/CONTRACTS.md §4.

Event envelope, event types, Nutrition object, card payloads and the Action Registry table.
Later phases import these; they must not invent parallel shapes.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Annotated, Any, Literal, Union
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.vocab import ActionRisk, Provenance, ResolutionStatus, Slot

CONTRACT_VERSION = 1


# ---------- 4.1 events ----------
class EventType(StrEnum):
    task_started = "task.started"
    step_started = "step.started"
    step_finished = "step.finished"
    step_failed = "step.failed"
    ack = "ack"
    tool_started = "tool.started"
    tool_finished = "tool.finished"
    card = "card"
    text_delta = "text.delta"
    value_upgraded = "value.upgraded"
    waiting_user = "waiting_user"
    task_finished = "task.finished"
    task_failed = "task.failed"
    # voice-only (WS /api/voice/stream); audio itself travels as binary frames
    caption_partial = "caption.partial"
    caption_final = "caption.final"
    tts_start = "tts.start"
    tts_end = "tts.end"
    barge_in = "barge_in"
    ui_navigate = "ui.navigate"
    ui_highlight = "ui.highlight"
    # B7 voice gateway (WS only, never stored)
    voice_ready = "voice.ready"
    voice_error = "voice.error"
    voice_trace = "voice.trace"


VOICE_ONLY_EVENTS = frozenset({EventType.caption_partial, EventType.caption_final, EventType.tts_start,
                               EventType.tts_end, EventType.barge_in, EventType.ui_navigate,
                               EventType.ui_highlight, EventType.voice_ready, EventType.voice_error,
                               EventType.voice_trace})


class EventEnvelope(BaseModel):
    """One event. SSE: `id: <seq>` + `event: <type>` + `data: <envelope json>`. Persisted in ai_task_events."""
    model_config = ConfigDict(use_enum_values=True)
    v: Literal[1] = 1
    task_id: UUID
    seq: int = Field(ge=1)
    type: EventType
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    data: dict[str, Any] = Field(default_factory=dict)


# ---------- 4.3 nutrition ----------
class Nutrients(BaseModel):
    kcal: float = Field(ge=0)
    protein_g: float | None = Field(default=None, ge=0)
    carbs_g: float | None = Field(default=None, ge=0)
    fat_g: float | None = Field(default=None, ge=0)
    fibre_g: float | None = Field(default=None, ge=0)
    sugar_g: float | None = Field(default=None, ge=0)
    sodium_mg: float | None = Field(default=None, ge=0)
    sfa_g: float | None = Field(default=None, ge=0)


class SourceRef(BaseModel):
    source_id: int | None = None
    title: str
    url: str | None = None
    attribution: str | None = None
    publisher: str | None = None


class Nutrition(Nutrients):
    """Every number shown or stored carries provenance, sources, confidence and status."""
    range: dict[str, tuple[float, float]] | None = None   # e.g. {"kcal": (410, 470)}
    provenance: Provenance
    sources: list[SourceRef] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    status: ResolutionStatus = ResolutionStatus.final
    portion: str | None = None                             # "1 plate (350 g)"
    resolution_id: int | None = None

    @model_validator(mode="after")
    def _sources_required(self):
        # Every provenance except user/demo/estimate must name at least one source.
        if self.provenance not in (Provenance.user, Provenance.demo, Provenance.estimate) and not self.sources:
            raise ValueError(f"provenance '{self.provenance}' requires at least one source")
        if self.range:
            for k, (lo, hi) in self.range.items():
                if lo > hi:
                    raise ValueError(f"range[{k}] lo > hi")
        return self


# ---------- 4.2 cards ----------
class _Card(BaseModel):
    model_config = ConfigDict(use_enum_values=True)


class Component(BaseModel):
    name: str
    role: str                                  # FoodRole value
    food_id: int | None = None
    nutrition: Nutrition | None = None


class RecoItemCard(_Card):
    card: Literal["reco_item"] = "reco_item"
    reco_item_id: UUID | None = None
    title: str                                 # combo title, e.g. "Dal tadka + jeera rice + kachumber"
    tier: Literal["best", "better", "good"]
    rank: int
    is_anchor: bool = False
    components: list[Component] = Field(min_length=1)
    nutrition: Nutrition
    reasons: list[str] = Field(default_factory=list)
    tweaks: list[str] = Field(default_factory=list)
    source_chip: "SourceChipCard | None" = None    # B8: place-aware provenance chip of the combo


class RecoListCard(_Card):
    card: Literal["reco_list"] = "reco_list"
    session_id: UUID | None = None
    kind: Literal["restaurant", "home"]
    slot: Slot | None = None
    headline: str
    items: list[RecoItemCard]                  # already ordered: anchor first, else best→better→good
    excluded: list[dict[str, Any]] = Field(default_factory=list)
    disclaimers: list[str] = Field(default_factory=list)


class MenuItemReview(BaseModel):
    menu_item_id: UUID | None = None
    page_no: int
    name: str
    section: str | None = None
    price: float | None = None
    currency: str | None = None
    declared_kcal: float | None = None
    veg_flag: str | None = None
    confidence: dict[str, float] = Field(default_factory=dict)   # per field
    low_confidence_fields: list[str] = Field(default_factory=list)
    description: str | None = None                               # B5: printed description (Extract)
    source_location: dict[str, Any] | None = None                # B5: Extract source (page/bbox) of the name


class MenuItemsReviewCard(_Card):
    card: Literal["menu_items_review"] = "menu_items_review"
    scan_id: UUID
    pages: list[dict[str, Any]]                # [{page_no, status: done|failed|pending, error?}]
    items: list[MenuItemReview]
    provisional: bool = False                  # True while only a fast-path read is available


class DaySummaryCard(_Card):
    card: Literal["day_summary"] = "day_summary"
    local_date: str
    totals: Nutrients
    targets: dict[str, float]
    remaining: dict[str, float]
    meals: list[dict[str, Any]] = Field(default_factory=list)


class LogDraftCard(_Card):
    card: Literal["log_draft"] = "log_draft"
    draft_id: str
    slot: Slot | None = None
    local_date: str | None = None
    items: list[dict[str, Any]]                # [{name, servings, quantity_g?, nutrition: Nutrition}]


class FollowupCard(_Card):
    card: Literal["followup"] = "followup"
    reminder_id: UUID
    prompt: str
    chosen: dict[str, Any] | None = None
    choices: list[dict[str, Any]] = Field(default_factory=list)


class SourceChipCard(_Card):
    card: Literal["source_chip"] = "source_chip"
    provenance: Provenance
    label: str                                 # "INDB · Based on Bengaluru sources"
    sources: list[SourceRef]
    place: str | None = None                   # B8: the shared region level named in the label (None = no phrase)


class UndoCard(_Card):
    card: Literal["undo"] = "undo"
    action_id: UUID
    label: str                                 # "Logged lunch"
    expires_at: datetime


class ConfirmCard(_Card):
    """B4: an assistant turn parked on a confirm_write action. The UI shows `prompt`; Confirm =
    POST /api/tasks/{task_id}/resume {"input": {"confirmed": true}}; Cancel = POST …/cancel."""
    card: Literal["confirm"] = "confirm"
    task_id: UUID
    action: str
    prompt: str
    args: dict[str, Any] = Field(default_factory=dict)


Card = Annotated[Union[RecoListCard, RecoItemCard, MenuItemsReviewCard, DaySummaryCard, LogDraftCard,
                       FollowupCard, SourceChipCard, UndoCard, ConfirmCard], Field(discriminator="card")]
RecoItemCard.model_rebuild()
RecoListCard.model_rebuild()


# ---------- 4.4 Action Registry table (B3 implements handlers against this) ----------
class ActionSpec(BaseModel):
    name: str
    risk: ActionRisk
    args: dict[str, str]                       # arg -> type/description (JSON schema generated in B3)
    inverse: str | None = None                 # how undo works; None for read / confirm_write
    ui_only: bool = False                      # client-side effect (navigate/open_camera)


def _a(name, risk, args, inverse=None, ui_only=False):
    return ActionSpec(name=name, risk=risk, args=args, inverse=inverse, ui_only=ui_only)


R, W, C = ActionRisk.read, ActionRisk.reversible_write, ActionRisk.confirm_write
ACTIONS: list[ActionSpec] = [
    _a("recommend_meals", R, {"context": "home|restaurant", "anchor": "str?", "slot": "Slot?", "constraints": "obj?"}),
    _a("make_it_fit", R, {"dish": "str"}),
    _a("compare", R, {"a": "str", "b": "str"}),
    _a("what_if", R, {"items": "list[str]"}),
    _a("resolve_nutrition", R, {"dish": "str", "portion": "str?", "place": "str?"}),
    _a("explain_dish", R, {"dish": "str"}),
    _a("start_menu_review", R, {"images": "list[upload]?", "text": "str?", "restaurant_name": "str?",
                                 "slot": "Slot?"}),
    _a("verify_menu", R, {"scan_id": "uuid", "items": "list[MenuItemReview]", "draft": "bool?"}),
    _a("draft_log", R, {"text": "str", "slot": "Slot?", "local_date": "date?"}),
    _a("choose_dish", W, {"session_id": "uuid", "reco_item_id": "uuid"},
       inverse="clear the choice on the follow-up reminder"),
    _a("confirm_log", W, {"draft_id": "str", "context": "MealContext?"}, inverse="soft-delete the created meal (deleted_at=now)"),
    _a("delete_meal", W, {"meal_id": "uuid"}, inverse="restore the meal (deleted_at=null) and rebuild habits"),
    _a("get_day", R, {"date": "date?"}),
    _a("list_followups", R, {}),
    _a("answer_followup", W, {"reminder_id": "uuid", "items": "list"},
       inverse="soft-delete the created meal and reopen the reminder (answered→sent)"),
    _a("dismiss_followup", W, {"reminder_id": "uuid"}, inverse="reopen the reminder (dismissed→sent)"),
    _a("recall", R, {"query": "str"}),
    _a("my_patterns", R, {"context": "str?"}),
    _a("remember_preference", W, {"fact": "str"}, inverse="restore previous user_memory value or remove the fact"),
    _a("forget_preference", W, {"memory_id": "uuid"}, inverse="restore the fact"),
    _a("get_profile", R, {}),
    _a("update_goal", W, {"type": "goal type?", "targets": "obj?"}, inverse="reactivate the previous goal/targets"),
    _a("set_quiet_hours", W, {"start": "time", "end": "time"}, inverse="restore previous quiet hours"),
    _a("set_location", W, {"consent": "LocationConsent", "city": "str?"}, inverse="restore previous location/consent"),
    _a("navigate", R, {"screen": "str", "params": "obj?"}, ui_only=True),
    _a("open_camera", R, {}, ui_only=True),
    _a("undo", W, {"action_id": "uuid?"}, inverse="(undo is itself not undoable; redo by repeating the action)"),
    _a("delete_history", C, {"before": "date?"}),
    _a("delete_account_data", C, {}),
]
ACTIONS_BY_NAME = {a.name: a for a in ACTIONS}

# Routes (CONTRACTS §4.5). v2 routes stay; v3 additions below. B0: no /internal/agent-tools route.
V3_ROUTES: list[tuple[str, str]] = [
    ("POST", "/api/assistant/turn"), ("WS", "/api/voice/stream"),
    ("GET", "/api/tasks/active"), ("GET", "/api/tasks/{task_id}"), ("GET", "/api/tasks/{task_id}/events"),
    ("POST", "/api/tasks/{task_id}/resume"), ("POST", "/api/tasks/{task_id}/cancel"),
    ("GET", "/api/actions"), ("POST", "/api/actions/{name}"), ("POST", "/api/actions/{action_id}/undo"),
    ("GET", "/api/memory"), ("PUT", "/api/memory/{memory_id}"), ("DELETE", "/api/memory/{memory_id}"),
    ("GET", "/api/home-picks"), ("PUT", "/api/me/location"),
    ("GET", "/api/voice/acks/{clip_id}"),   # B7
]
