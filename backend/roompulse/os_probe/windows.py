"""Windows 11 OS probe using ctypes (GetLastInputInfo, LockWorkStation, SetSuspendState) & psutil."""

from __future__ import annotations

import ctypes
import platform
from ctypes import Structure, byref, c_uint, create_unicode_buffer, sizeof

from roompulse.os_probe.base import OSProbe
from roompulse.schemas import PowerActionResult, SystemStatus


class _LASTINPUTINFO(Structure):
    _fields_ = [("cbSize", c_uint), ("dwTime", c_uint)]


class WindowsOSProbe(OSProbe):
    """Lightweight Windows 11 probe requiring zero admin privileges."""

    @property
    def name(self) -> str:
        return "windows11_ctypes"

    def _get_idle_seconds(self) -> int:
        if platform.system().lower() != "windows":
            return 0
        try:
            lii = _LASTINPUTINFO()
            lii.cbSize = sizeof(_LASTINPUTINFO)
            if ctypes.windll.user32.GetLastInputInfo(byref(lii)):  # type: ignore[attr-defined]
                tick = ctypes.windll.kernel32.GetTickCount()  # type: ignore[attr-defined]
                elapsed_ms = (tick - lii.dwTime) & 0xFFFFFFFF
                return max(0, int(elapsed_ms // 1000))
        except Exception:
            pass
        return 0

    def _get_foreground_title(self) -> str:
        if platform.system().lower() != "windows":
            return "Unknown Window"
        try:
            user32 = ctypes.windll.user32  # type: ignore[attr-defined]
            hwnd = user32.GetForegroundWindow()
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                return buf.value
        except Exception:
            pass
        return "Desktop"

    def _get_battery(self) -> tuple[int, bool]:
        try:
            import psutil  # type: ignore[import-not-found]

            batt = psutil.sensors_battery()
            if batt is not None:
                return int(round(batt.percent)), bool(batt.power_plugged)
        except Exception:
            pass
        return 100, True

    def get_status(self) -> SystemStatus:
        battery_percent, is_plugged = self._get_battery()
        title = self._get_foreground_title()
        app = title.split(" - ")[-1].strip() if " - " in title else "WindowsApp"
        return SystemStatus(
            os_name="Windows 11",
            is_awake=True,
            battery_percent=battery_percent,
            is_plugged=is_plugged,
            idle_seconds=self._get_idle_seconds(),
            active_app=app,
            active_title=title,
            open_tabs_count=0,
        )

    def _execute_lock(self) -> PowerActionResult:
        if platform.system().lower() != "windows":
            return PowerActionResult(
                action="lock",
                executed=False,
                mode="error",
                message="WindowsOSProbe lock attempted on non-Windows host.",
            )
        try:
            ok = bool(ctypes.windll.user32.LockWorkStation())  # type: ignore[attr-defined]
            return PowerActionResult(
                action="lock",
                executed=ok,
                mode="executed" if ok else "error",
                message="Locked Windows workstation." if ok else "LockWorkStation returned False.",
            )
        except Exception as exc:
            return PowerActionResult(action="lock", executed=False, mode="error", message=str(exc))

    def _execute_sleep(self) -> PowerActionResult:
        if platform.system().lower() != "windows":
            return PowerActionResult(
                action="sleep",
                executed=False,
                mode="error",
                message="WindowsOSProbe sleep attempted on non-Windows host.",
            )
        try:
            # SetSuspendState(bHibernate=False, bForce=False, bWakeupEventsDisabled=False)
            ok = bool(ctypes.windll.powrprof.SetSuspendState(False, False, False))  # type: ignore[attr-defined]
            return PowerActionResult(
                action="sleep",
                executed=ok,
                mode="executed" if ok else "error",
                message="Sent laptop to sleep." if ok else "SetSuspendState returned False.",
            )
        except Exception as exc:
            return PowerActionResult(action="sleep", executed=False, mode="error", message=str(exc))
