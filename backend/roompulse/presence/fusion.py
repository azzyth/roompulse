"""Two-way presence fusion state machine with debounce, grace window, cooldown, and snooze."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Literal

from roompulse.schemas import PresenceState, TriggerType


VerificationMethod = Literal["wifi_heartbeat", "ggwave_ultrasonic", "ggwave_audible", "simulator"]


@dataclass
class FusionTransition:
    """Result emitted when evaluating a heartbeat, timeout tick, or simulator trigger."""

    prev_state: PresenceState
    new_state: PresenceState
    trigger: TriggerType | None = None
    should_emit_alert: bool = False
    suppressed_reason: str | None = None
    verified_same_room: bool = False
    verification_method: VerificationMethod = "wifi_heartbeat"


class PresenceFusionEngine:
    """Anti-flapping 2-way proximity state machine (`enter_room` + `leave_room`)."""

    def __init__(
        self,
        *,
        debounce_enter_sec: int = 10,
        heartbeat_timeout_sec: int = 45,
        leave_grace_sec: int = 60,
        alert_cooldown_sec: int = 900,
        now_fn: Callable[[], float] | None = None,
    ) -> None:
        self.debounce_enter_sec = max(1, debounce_enter_sec)
        self.heartbeat_timeout_sec = max(5, heartbeat_timeout_sec)
        self.leave_grace_sec = max(5, leave_grace_sec)
        self.alert_cooldown_sec = max(0, alert_cooldown_sec)
        self._now = now_fn or time.monotonic

        self.state: PresenceState = "away"
        self.verified_same_room: bool = False
        self.verification_method: VerificationMethod = "wifi_heartbeat"

        self._candidate_since: float | None = None
        self._last_heartbeat_at: float | None = None
        self._leaving_since: float | None = None
        self._last_alert_at: dict[TriggerType, float] = {}
        self._snoozed_until: float = 0.0

    def snooze(self, minutes: int) -> float:
        """Pause outgoing alerts for `minutes` minutes."""
        self._snoozed_until = self._now() + max(1, minutes) * 60
        return self._snoozed_until

    def is_snoozed(self) -> bool:
        return self._now() < self._snoozed_until

    def _can_emit(self, trigger: TriggerType, now: float) -> tuple[bool, str | None]:
        if now < self._snoozed_until:
            return False, "snoozed"
        last = self._last_alert_at.get(trigger)
        if last is not None and (now - last) < self.alert_cooldown_sec:
            return False, "cooldown"
        return True, None

    def on_heartbeat(
        self,
        *,
        ggwave_verified: bool = False,
        ggwave_mode: Literal["ultrasonic", "audible"] | None = None,
    ) -> FusionTransition:
        """Process an incoming Wi-Fi heartbeat (optionally paired with a verified ggwave token)."""
        now = self._now()
        prev = self.state
        self._last_heartbeat_at = now
        self._leaving_since = None

        if ggwave_verified:
            self.verified_same_room = True
            self.verification_method = (
                "ggwave_audible" if ggwave_mode == "audible" else "ggwave_ultrasonic"
            )
        elif self.state == "away":
            self.verified_same_room = False
            self.verification_method = "wifi_heartbeat"

        if self.state == "away":
            if ggwave_verified:
                self.state = "in_room"
                self._candidate_since = None
                allowed, reason = self._can_emit("enter_room", now)
                if allowed:
                    self._last_alert_at["enter_room"] = now
                return FusionTransition(
                    prev_state=prev,
                    new_state=self.state,
                    trigger="enter_room",
                    should_emit_alert=allowed,
                    suppressed_reason=reason,
                    verified_same_room=self.verified_same_room,
                    verification_method=self.verification_method,
                )
            self.state = "room_candidate"
            self._candidate_since = now
            return FusionTransition(
                prev_state=prev,
                new_state=self.state,
                verified_same_room=self.verified_same_room,
                verification_method=self.verification_method,
            )

        if self.state == "room_candidate":
            elapsed = now - (self._candidate_since or now)
            if ggwave_verified or elapsed >= self.debounce_enter_sec:
                self.state = "in_room"
                self._candidate_since = None
                allowed, reason = self._can_emit("enter_room", now)
                if allowed:
                    self._last_alert_at["enter_room"] = now
                return FusionTransition(
                    prev_state=prev,
                    new_state=self.state,
                    trigger="enter_room",
                    should_emit_alert=allowed,
                    suppressed_reason=reason,
                    verified_same_room=self.verified_same_room,
                    verification_method=self.verification_method,
                )
            return FusionTransition(
                prev_state=prev,
                new_state=self.state,
                verified_same_room=self.verified_same_room,
                verification_method=self.verification_method,
            )

        if self.state == "leaving_candidate":
            # Phone came back before grace window elapsed — no leave alarm.
            self.state = "in_room"
            return FusionTransition(
                prev_state=prev,
                new_state=self.state,
                verified_same_room=self.verified_same_room,
                verification_method=self.verification_method,
            )

        # Already in_room: refresh verification flag if newly verified by ggwave.
        return FusionTransition(
            prev_state=prev,
            new_state=self.state,
            verified_same_room=self.verified_same_room,
            verification_method=self.verification_method,
        )

    def on_tick(self) -> FusionTransition:
        """Evaluate heartbeat expiration and leave grace window transitions."""
        now = self._now()
        prev = self.state

        if self.state == "room_candidate":
            if self._last_heartbeat_at is None or (now - self._last_heartbeat_at) > self.heartbeat_timeout_sec:
                self.state = "away"
                self._candidate_since = None
                self.verified_same_room = False
                return FusionTransition(
                    prev_state=prev,
                    new_state=self.state,
                    verified_same_room=False,
                    verification_method=self.verification_method,
                )
            return FusionTransition(
                prev_state=prev,
                new_state=self.state,
                verified_same_room=self.verified_same_room,
                verification_method=self.verification_method,
            )

        if self.state == "in_room":
            if self._last_heartbeat_at is not None and (now - self._last_heartbeat_at) > self.heartbeat_timeout_sec:
                self.state = "leaving_candidate"
                self._leaving_since = now
            return FusionTransition(
                prev_state=prev,
                new_state=self.state,
                verified_same_room=self.verified_same_room,
                verification_method=self.verification_method,
            )

        if self.state == "leaving_candidate":
            elapsed_leaving = now - (self._leaving_since or now)
            if elapsed_leaving >= self.leave_grace_sec:
                self.state = "away"
                self._leaving_since = None
                self.verified_same_room = False
                allowed, reason = self._can_emit("leave_room", now)
                if allowed:
                    self._last_alert_at["leave_room"] = now
                return FusionTransition(
                    prev_state=prev,
                    new_state=self.state,
                    trigger="leave_room",
                    should_emit_alert=allowed,
                    suppressed_reason=reason,
                    verified_same_room=False,
                    verification_method=self.verification_method,
                )
            return FusionTransition(
                prev_state=prev,
                new_state=self.state,
                verified_same_room=self.verified_same_room,
                verification_method=self.verification_method,
            )

        return FusionTransition(
            prev_state=prev,
            new_state=self.state,
            verified_same_room=self.verified_same_room,
            verification_method=self.verification_method,
        )

    def force_demo_transition(
        self,
        trigger: TriggerType,
        *,
        verified_same_room: bool = False,
        method: VerificationMethod = "simulator",
    ) -> FusionTransition:
        """Force a deterministic state transition for live portfolio demos."""
        now = self._now()
        prev = self.state
        if trigger == "enter_room":
            self.state = "in_room"
            self._last_heartbeat_at = now
            self.verified_same_room = verified_same_room
            self.verification_method = method
        elif trigger == "leave_room":
            self.state = "away"
            self.verified_same_room = False
            self.verification_method = method
        else:
            self._last_heartbeat_at = now
            self.verified_same_room = verified_same_room
            self.verification_method = method

        return FusionTransition(
            prev_state=prev,
            new_state=self.state,
            trigger=trigger,
            should_emit_alert=True,
            verified_same_room=self.verified_same_room,
            verification_method=self.verification_method,
        )
