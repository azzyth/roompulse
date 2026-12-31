"""Loopback-only ActivityWatch HTTP collector with sensitive-title redaction & JSON importer.

Security note: ActivityWatch's local Python server (localhost:5600) has no API key auth.
This collector strictly enforces loopback hosts (127.0.0.1 / localhost) and never proxies
raw buckets to the LAN.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from roompulse.schemas import SystemStatus, WindowEvent


ALLOWED_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def redact_window_event(event: WindowEvent, redact_keywords: list[str]) -> WindowEvent:
    """Scrub sensitive window titles or URLs locally before leaving localhost."""
    haystack = f"{event.app} {event.title} {event.url or ''}".lower()
    if any(kw in haystack for kw in redact_keywords):
        return event.model_copy(
            update={
                "title": "[Redacted private window]",
                "url": None,
                "redacted": True,
            }
        )
    return event


class ActivityWatchCollector:
    """Reads bounded, redacted window/web/AFK events from local ActivityWatch."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:5600",
        redact_keywords: list[str] | None = None,
        timeout_sec: float = 1.5,
    ) -> None:
        parsed = urllib.parse.urlparse(base_url)
        if parsed.hostname not in ALLOWED_LOOPBACK_HOSTS:
            raise ValueError(
                f"ActivityWatch base_url must be loopback-only (got host={parsed.hostname!r})."
            )
        self.base_url = base_url.rstrip("/")
        self.redact_keywords = [k.lower() for k in (redact_keywords or [])]
        self.timeout_sec = timeout_sec
        self._last_connected = False

    @property
    def connected(self) -> bool:
        return self._last_connected

    def _get_json(self, path: str) -> Any:
        url = f"{self.base_url}/api/0/{path.lstrip('/')}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def ping(self) -> bool:
        try:
            self._get_json("info")
            self._last_connected = True
            return True
        except Exception:
            self._last_connected = False
            return False

    def fetch_recent_events(
        self,
        minutes: int = 45,
        fallback_status: SystemStatus | None = None,
    ) -> list[WindowEvent]:
        """Fetch recent redacted events from ActivityWatch, or gracefully synthesize from OS probe."""
        try:
            buckets: dict[str, Any] = self._get_json("buckets/")
            self._last_connected = True
        except Exception:
            self._last_connected = False
            return self._fallback_events(fallback_status)

        now = datetime.now(timezone.utc)
        start = (now - timedelta(minutes=minutes)).isoformat()
        end = now.isoformat()

        collected: list[WindowEvent] = []
        for bucket_id, meta in buckets.items():
            btype = str(meta.get("type", ""))
            if btype not in {"currentwindow", "web.tab.current"}:
                continue
            qs = urllib.parse.urlencode({"start": start, "end": end, "limit": 80})
            try:
                raw_events = self._get_json(f"buckets/{urllib.parse.quote(bucket_id)}/events?{qs}")
            except Exception:
                continue
            for item in raw_events:
                data = item.get("data") or {}
                ts_raw = item.get("timestamp")
                try:
                    ts = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
                except ValueError:
                    ts = now
                ev = WindowEvent(
                    timestamp=ts,
                    duration_sec=max(0.0, float(item.get("duration", 0.0))),
                    app=str(data.get("app") or btype),
                    title=str(data.get("title") or "Untitled"),
                    url=data.get("url"),
                )
                collected.append(redact_window_event(ev, self.redact_keywords))

        if not collected:
            return self._fallback_events(fallback_status)
        collected.sort(key=lambda e: e.timestamp, reverse=True)
        return collected[:50]

    def _fallback_events(self, status: SystemStatus | None) -> list[WindowEvent]:
        if status is None:
            return []
        now = status.timestamp
        demo_events = [
            WindowEvent(
                timestamp=now,
                duration_sec=420.0,
                app=status.active_app,
                title=status.active_title,
            ),
            WindowEvent(
                timestamp=now - timedelta(minutes=8),
                duration_sec=300.0,
                app="chrome.exe",
                title="Google Scholar — Proximity Context-Aware Nudging for Students",
                url="https://scholar.google.com",
            ),
            WindowEvent(
                timestamp=now - timedelta(minutes=16),
                duration_sec=210.0,
                app="chrome.exe",
                title="Notion — Target Skripsi Minggu Ini",
                url="https://notion.so",
            ),
        ]
        return [redact_window_event(ev, self.redact_keywords) for ev in demo_events]

    def import_bucket_export(self, export_path: Path) -> list[WindowEvent]:
        """Parse an exported ActivityWatch JSON file (`buckets` dict or single bucket export)."""
        raw = json.loads(export_path.read_text(encoding="utf-8"))
        buckets = raw.get("buckets", raw) if isinstance(raw, dict) else {}
        events: list[WindowEvent] = []
        for bucket_id, bucket_body in buckets.items():
            if not isinstance(bucket_body, dict):
                continue
            for item in bucket_body.get("events", []):
                data = item.get("data") or {}
                ts_raw = item.get("timestamp")
                if not ts_raw:
                    continue
                try:
                    ts = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
                except ValueError:
                    continue
                ev = WindowEvent(
                    timestamp=ts,
                    duration_sec=max(0.0, float(item.get("duration", 0.0))),
                    app=str(data.get("app") or bucket_id),
                    title=str(data.get("title") or data.get("status") or ""),
                    url=data.get("url"),
                )
                events.append(redact_window_event(ev, self.redact_keywords))
        events.sort(key=lambda e: e.timestamp)
        return events
