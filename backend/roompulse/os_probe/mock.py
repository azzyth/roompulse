"""Mutable cross-platform Mock OS probe for Linux/macOS development, tests, and live demos."""

from __future__ import annotations

import platform

from roompulse.os_probe.base import OSProbe
from roompulse.schemas import PowerActionResult, SystemStatus, utc_now


class MockOSProbe(OSProbe):
    """Simulates a student's Windows 11 laptop state for reproducible demos and tests."""

    def __init__(self, dry_run: bool = True, allow_power_actions: bool = False) -> None:
        super().__init__(dry_run=dry_run, allow_power_actions=allow_power_actions)
        self._state = SystemStatus(
            os_name=f"{platform.system()} (Windows 11 Demo Profile)",
            is_awake=True,
            battery_percent=42,
            is_plugged=False,
            idle_seconds=840,
            active_app="WINWORD.EXE",
            active_title="Draft_Bab3_Skripsi_Revisi2.docx - Microsoft Word",
            open_tabs_count=7,
        )

    @property
    def name(self) -> str:
        return "mock_demo_probe"

    def set_state(
        self,
        *,
        battery_percent: int | None = None,
        is_plugged: bool | None = None,
        idle_seconds: int | None = None,
        is_awake: bool | None = None,
        active_app: str | None = None,
        active_title: str | None = None,
        open_tabs_count: int | None = None,
    ) -> SystemStatus:
        """Mutate simulated laptop telemetry for demo scenarios or tests."""
        updates: dict[str, object] = {"timestamp": utc_now()}
        if battery_percent is not None:
            updates["battery_percent"] = max(0, min(100, battery_percent))
        if is_plugged is not None:
            updates["is_plugged"] = is_plugged
        if idle_seconds is not None:
            updates["idle_seconds"] = max(0, idle_seconds)
        if is_awake is not None:
            updates["is_awake"] = is_awake
        if active_app is not None:
            updates["active_app"] = active_app
        if active_title is not None:
            updates["active_title"] = active_title
        if open_tabs_count is not None:
            updates["open_tabs_count"] = max(0, open_tabs_count)
        self._state = self._state.model_copy(update=updates)
        return self._state

    def get_status(self) -> SystemStatus:
        return self._state.model_copy(update={"timestamp": utc_now()})

    def _execute_lock(self) -> PowerActionResult:
        return PowerActionResult(
            action="lock",
            executed=True,
            mode="executed",
            message="Mock probe: workstation locked.",
        )

    def _execute_sleep(self) -> PowerActionResult:
        self._state = self._state.model_copy(update={"is_awake": False, "timestamp": utc_now()})
        return PowerActionResult(
            action="sleep",
            executed=True,
            mode="executed",
            message="Mock probe: laptop suspended.",
        )
