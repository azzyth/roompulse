"""Tests for ntfy action buttons, HMAC anti-replay command verification, ggwave WAV, and DRY_RUN guard."""

from __future__ import annotations

import json
import time
import wave
import io

from roompulse.os_probe.mock import MockOSProbe
from roompulse.presence.ggwave_bridge import GGWaveBridge
from roompulse.schemas import ContextCard, ContextSummary, HabitPrediction, SystemStatus
from roompulse.transport.ntfy_client import NtfyClient
from roompulse.transport.pairing import sign_command, verify_command_signature


def test_dry_run_and_policy_block_power_actions() -> None:
    probe_dry = MockOSProbe(dry_run=True, allow_power_actions=True)
    res_dry = probe_dry.sleep_machine()
    assert res_dry.executed is False
    assert res_dry.mode == "dry_run"

    probe_policy = MockOSProbe(dry_run=False, allow_power_actions=False)
    res_pol = probe_policy.lock_screen()
    assert res_pol.executed is False
    assert res_pol.mode == "blocked_by_policy"


def test_hmac_command_signature_and_anti_replay() -> None:
    secret = "test-secret-key"
    now = int(time.time())
    sig = sign_command("sleep", now, secret)

    ok, reason = verify_command_signature(action="sleep", timestamp=now, signature=sig, secret=secret, now_ts=now + 10)
    assert ok is True and reason == "ok"

    ok_old, reason_old = verify_command_signature(
        action="sleep", timestamp=now - 120, signature=sig, secret=secret, now_ts=now
    )
    assert ok_old is False and reason_old == "timestamp_expired"

    ok_bad, reason_bad = verify_command_signature(
        action="sleep", timestamp=now, signature="deadbeef", secret=secret, now_ts=now
    )
    assert ok_bad is False and reason_bad == "invalid_signature"


def test_ntfy_payload_and_command_parsing() -> None:
    secret = "roompulse-secret"
    client = NtfyClient(
        enabled=False,
        base_url="https://ntfy.sh",
        alert_topic="rp-alert-test",
        cmd_topic="rp-cmd-test",
        command_secret=secret,
        dashboard_url="http://192.168.1.10:8765",
    )
    card = ContextCard(
        card_id="abc123",
        lang="id",
        presence_state="away",
        trigger="leave_room",
        system=SystemStatus(os_name="Windows 11", battery_percent=30),
        summary=ContextSummary(
            category="docs",
            headline="Laptop masih nyala di kamar (30%)",
            body="Kamu kayaknya keluar kamar, mau di-sleep?",
            next_steps=["Sleep laptop"],
            keywords=["skripsi"],
        ),
        prediction=HabitPrediction(
            should_notify_high_priority=True,
            probability=0.84,
            recommended_ntfy_priority=5,
            model_name="LogisticRegression",
            inference_ms=0.01,
        ),
        voice_nudge_text="Laptop masih nyala",
    )
    res = client.publish_card(card)
    assert res.sent is False
    assert res.mode == "preview_only"
    assert res.payload["priority"] == 5
    labels = [a["label"] for a in res.payload["actions"]]
    assert "Buka Kartu" in labels and "Snooze 15m" in labels and "Sleep Laptop" in labels

    now = int(time.time())
    signed_msg = json.dumps(
        {"action": "snooze", "snooze_minutes": 15, "timestamp": now, "signature": sign_command("snooze", now, secret)}
    )
    parsed, reason = client.parse_signed_command(signed_msg, now_ts=now)
    assert reason == "ok" and parsed is not None and parsed["action"] == "snooze"


def test_ggwave_token_and_valid_wav_generation() -> None:
    bridge = GGWaveBridge()
    tok = bridge.issue_token(mode="ultrasonic")
    valid, mode = bridge.verify_token(tok.token)
    assert valid is True and mode == "ultrasonic"

    wav_bytes = bridge.encode_wav(tok.token, mode="ultrasonic")
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 48000
        assert wf.getnframes() > 1000
