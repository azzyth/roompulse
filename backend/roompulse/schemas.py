"""Shared Pydantic schemas for RoomPulse REST API, WebSocket events, and ML pipeline."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field


PresenceState = Literal["away", "room_candidate", "in_room", "leaving_candidate"]
TriggerType = Literal["enter_room", "leave_room", "manual_check"]
LangCode = Literal["id", "en"]
ActivityCategory = Literal["study", "coding", "docs", "browsing", "media", "gaming", "idle"]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SystemStatus(BaseModel):
    """Snapshot of the laptop's current power and activity state."""

    os_name: str
    is_awake: bool = True
    battery_percent: int = Field(default=75, ge=0, le=100)
    is_plugged: bool = False
    idle_seconds: int = Field(default=0, ge=0)
    active_app: str = "Code.exe"
    active_title: str = "roompulse — train_eval.py"
    open_tabs_count: int = Field(default=5, ge=0)
    timestamp: datetime = Field(default_factory=utc_now)


class WindowEvent(BaseModel):
    """Normalized window or browser tab event (from ActivityWatch or OS probe)."""

    timestamp: datetime
    duration_sec: float = Field(ge=0.0)
    app: str
    title: str
    url: str | None = None
    redacted: bool = False


class FeatureContribution(BaseModel):
    """Human-readable reason from the Habit Predictor ML model."""

    feature: str
    impact: float
    label_id: str
    label_en: str


class HabitPrediction(BaseModel):
    """Output from the adaptive Habit Predictor."""

    should_notify_high_priority: bool
    probability: float = Field(ge=0.0, le=1.0)
    recommended_ntfy_priority: int = Field(ge=1, le=5)
    model_name: str
    inference_ms: float
    reasons: list[FeatureContribution] = Field(default_factory=list)


class ContextSummary(BaseModel):
    """Natural ID/EN summary for Notion-style cards and ntfy alerts."""

    category: ActivityCategory
    headline: str
    body: str
    next_steps: list[str]
    keywords: list[str]
    redacted_count: int = 0
    summarizer_backend: str = "extractive_nlp"


class ContextCard(BaseModel):
    """Full Notion-style context card served to the PWA and summarized for ntfy."""

    card_id: str
    lang: LangCode
    presence_state: PresenceState
    trigger: TriggerType
    verified_same_room: bool = False
    verification_method: Literal["wifi_heartbeat", "ggwave_ultrasonic", "ggwave_audible", "simulator"] = (
        "wifi_heartbeat"
    )
    system: SystemStatus
    summary: ContextSummary
    prediction: HabitPrediction
    voice_nudge_text: str
    dry_run: bool = True
    generated_at: datetime = Field(default_factory=utc_now)


class HeartbeatRequest(BaseModel):
    """Phone Wi-Fi heartbeat payload sent to the laptop agent."""

    device_id: str = "android-phone"
    rssi_hint: int | None = None
    ggwave_token: str | None = None
    ggwave_mode: Literal["ultrasonic", "audible"] | None = None


class SimulateRequest(BaseModel):
    """Demo simulator request for portfolio showcase without physical movement."""

    scenario: Literal[
        "enter_room",
        "leave_room",
        "low_battery_away",
        "late_night_study",
        "ggwave_verify",
        "media_chill",
    ]
    lang: LangCode = "id"


class ActionRequest(BaseModel):
    """User action triggered from the PWA or an ntfy action button."""

    action: Literal["snooze", "start_pomodoro", "lock", "sleep", "feedback_helpful", "feedback_dismiss"]
    snooze_minutes: int = Field(default=15, ge=1, le=240)
    card_id: str | None = None
    trigger: TriggerType | None = None
    timestamp: int | None = None
    signature: str | None = None


class TodoItem(BaseModel):
    """Local Notion-style checklist item synced to SQLite."""

    id: str
    text: str
    done: bool = False
    context_tag: str = "general"
    created_at: datetime = Field(default_factory=utc_now)


class TodoCreate(BaseModel):
    text: str = Field(min_length=1, max_length=280)
    context_tag: str = "general"


class TodoUpdate(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=280)
    done: bool | None = None


class PowerActionResult(BaseModel):
    """Result of an OS power action (Lock or Sleep)."""

    action: Literal["lock", "sleep"]
    executed: bool
    mode: Literal["dry_run", "blocked_by_policy", "executed", "error"]
    message: str


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    os_probe: str
    activitywatch_connected: bool
    ggwave_native: bool
    velvetvoice_enabled: bool
    olmicro_enabled: bool
    dry_run: bool
    allow_power_actions: bool
    presence_state: PresenceState
    model_loaded: str
    details: dict[str, Any] = Field(default_factory=dict)
