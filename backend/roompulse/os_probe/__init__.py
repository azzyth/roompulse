"""Cross-platform OS probe adapters (Windows 11 + Mock/Linux)."""

from __future__ import annotations

import platform

from roompulse.config import Settings
from roompulse.os_probe.base import OSProbe
from roompulse.os_probe.mock import MockOSProbe
from roompulse.os_probe.windows import WindowsOSProbe


def create_os_probe(settings: Settings) -> OSProbe:
    """Return Windows 11 probe on Windows, or MockOSProbe on Linux/macOS/CI."""
    if platform.system().lower() == "windows":
        return WindowsOSProbe(
            dry_run=settings.dry_run,
            allow_power_actions=settings.allow_power_actions,
        )
    return MockOSProbe(
        dry_run=settings.dry_run,
        allow_power_actions=settings.allow_power_actions,
    )


__all__ = ["OSProbe", "MockOSProbe", "WindowsOSProbe", "create_os_probe"]
