"""Abstract interface for OS power, idle, and battery probes."""

from __future__ import annotations

from abc import ABC, abstractmethod

from roompulse.schemas import PowerActionResult, SystemStatus


class OSProbe(ABC):
    """OS-specific probe with mandatory DRY_RUN and opt-in safety checks."""

    def __init__(self, dry_run: bool = True, allow_power_actions: bool = False) -> None:
        self.dry_run = dry_run
        self.allow_power_actions = allow_power_actions

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable adapter identifier."""

    @abstractmethod
    def get_status(self) -> SystemStatus:
        """Read current laptop awake state, battery, idle time, and foreground window."""

    def lock_screen(self) -> PowerActionResult:
        """Lock screen only when dry_run=False and allow_power_actions=True."""
        guard = self._check_guard("lock")
        if guard is not None:
            return guard
        return self._execute_lock()

    def sleep_machine(self) -> PowerActionResult:
        """Suspend laptop only when dry_run=False and allow_power_actions=True."""
        guard = self._check_guard("sleep")
        if guard is not None:
            return guard
        return self._execute_sleep()

    def _check_guard(self, action: str) -> PowerActionResult | None:
        if self.dry_run:
            return PowerActionResult(
                action=action,  # type: ignore[arg-type]
                executed=False,
                mode="dry_run",
                message=f"DRY_RUN active: simulated '{action}' without touching OS power state.",
            )
        if not self.allow_power_actions:
            return PowerActionResult(
                action=action,  # type: ignore[arg-type]
                executed=False,
                mode="blocked_by_policy",
                message=(
                    f"Blocked '{action}': set ROOMPULSE_ALLOW_POWER_ACTIONS=true "
                    "and ROOMPULSE_DRY_RUN=false to opt in."
                ),
            )
        return None

    @abstractmethod
    def _execute_lock(self) -> PowerActionResult:
        """Perform actual OS lock command."""

    @abstractmethod
    def _execute_sleep(self) -> PowerActionResult:
        """Perform actual OS sleep/suspend command."""
