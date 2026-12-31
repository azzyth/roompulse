"""Unit tests for sensitive-title redaction, activity classification, and natural ID/EN copy."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from roompulse.collectors.activitywatch import ActivityWatchCollector, redact_window_event
from roompulse.nlp.summarizer import ContextSummarizer, classify_activity
from roompulse.schemas import SystemStatus, WindowEvent


def test_activitywatch_rejects_non_loopback_host() -> None:
    with pytest.raises(ValueError):
        ActivityWatchCollector(base_url="http://192.168.1.50:5600")


def test_redaction_scrubs_sensitive_titles() -> None:
    ev = WindowEvent(
        timestamp=datetime.now(timezone.utc),
        duration_sec=30.0,
        app="chrome.exe",
        title="KlikBCA Internet Banking - OTP Verification",
        url="https://ibank.klikbca.com",
    )
    redacted = redact_window_event(ev, ["bca", "otp", "password"])
    assert redacted.redacted is True
    assert "BCA" not in redacted.title
    assert redacted.url is None


def test_summarizer_id_and_en_natural_copy() -> None:
    now = datetime.now(timezone.utc)
    status = SystemStatus(
        os_name="Windows 11",
        battery_percent=38,
        is_plugged=False,
        idle_seconds=900,
        active_app="WINWORD.EXE",
        active_title="Draft_Bab3_Skripsi.docx - Microsoft Word",
        open_tabs_count=7,
        timestamp=now,
    )
    events = [
        WindowEvent(timestamp=now, duration_sec=300, app="WINWORD.EXE", title="Draft_Bab3_Skripsi.docx"),
        WindowEvent(
            timestamp=now,
            duration_sec=40,
            app="chrome.exe",
            title="[Redacted private window]",
            redacted=True,
        ),
    ]
    assert classify_activity(events, status) == "docs"

    summarizer = ContextSummarizer()
    sum_id, voice_id = summarizer.summarize(status=status, events=events, trigger="enter_room", lang="id")
    assert sum_id.category == "docs"
    assert sum_id.redacted_count == 1
    assert "Draft_Bab3_Skripsi.docx" in sum_id.body
    assert "38%" in sum_id.body
    assert "As an AI" not in sum_id.body
    assert len(voice_id) > 15

    sum_en, voice_en = summarizer.summarize(status=status, events=events, trigger="leave_room", lang="en")
    assert "38%" in sum_en.body
    assert "As an AI" not in sum_en.body
    assert "optimize your productivity" not in sum_en.body.lower()
    assert len(voice_en) > 15
