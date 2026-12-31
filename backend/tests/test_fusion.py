"""Unit tests for the two-way PresenceFusionEngine state machine."""

from __future__ import annotations

from roompulse.presence.fusion import PresenceFusionEngine


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def test_enter_room_debounce_and_cooldown() -> None:
    clock = FakeClock()
    engine = PresenceFusionEngine(
        debounce_enter_sec=10,
        heartbeat_timeout_sec=30,
        leave_grace_sec=40,
        alert_cooldown_sec=900,
        now_fn=clock,
    )

    tr1 = engine.on_heartbeat()
    assert tr1.prev_state == "away"
    assert tr1.new_state == "room_candidate"
    assert tr1.trigger is None

    clock.advance(5)
    tr2 = engine.on_heartbeat()
    assert tr2.new_state == "room_candidate"

    clock.advance(6)
    tr3 = engine.on_heartbeat()
    assert tr3.new_state == "in_room"
    assert tr3.trigger == "enter_room"
    assert tr3.should_emit_alert is True


def test_ggwave_fast_path_verifies_same_room() -> None:
    clock = FakeClock()
    engine = PresenceFusionEngine(debounce_enter_sec=10, now_fn=clock)

    tr = engine.on_heartbeat(ggwave_verified=True, ggwave_mode="ultrasonic")
    assert tr.new_state == "in_room"
    assert tr.trigger == "enter_room"
    assert tr.verified_same_room is True
    assert tr.verification_method == "ggwave_ultrasonic"
    assert tr.should_emit_alert is True


def test_leave_room_grace_window_prevents_flapping() -> None:
    clock = FakeClock()
    engine = PresenceFusionEngine(
        debounce_enter_sec=5,
        heartbeat_timeout_sec=20,
        leave_grace_sec=30,
        alert_cooldown_sec=300,
        now_fn=clock,
    )
    engine.on_heartbeat(ggwave_verified=True)
    assert engine.state == "in_room"

    # Wi-Fi drops for 25s -> enters leaving_candidate
    clock.advance(25)
    tr_cand = engine.on_tick()
    assert tr_cand.new_state == "leaving_candidate"
    assert tr_cand.trigger is None

    # Phone reconnects within grace window -> recovers without false leave alarm
    clock.advance(10)
    tr_back = engine.on_heartbeat()
    assert tr_back.new_state == "in_room"
    assert tr_back.trigger is None

    # Now drop and wait past grace window -> triggers leave_room
    clock.advance(25)
    assert engine.on_tick().new_state == "leaving_candidate"
    clock.advance(31)
    tr_leave = engine.on_tick()
    assert tr_leave.new_state == "away"
    assert tr_leave.trigger == "leave_room"
    assert tr_leave.should_emit_alert is True


def test_snooze_suppresses_alerts() -> None:
    clock = FakeClock()
    engine = PresenceFusionEngine(now_fn=clock)
    engine.snooze(15)
    assert engine.is_snoozed() is True

    tr = engine.on_heartbeat(ggwave_verified=True)
    assert tr.trigger == "enter_room"
    assert tr.should_emit_alert is False
    assert tr.suppressed_reason == "snoozed"
