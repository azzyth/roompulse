"""ntfy bidirectional transport: publish Notion-style alert + action buttons, poll private command topic."""

from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass
from typing import Any

from roompulse.schemas import ContextCard
from roompulse.transport.pairing import sign_command, verify_command_signature


@dataclass
class NtfyPublishResult:
    sent: bool
    mode: str
    payload: dict[str, Any]
    error: str | None = None


class NtfyClient:
    """Firewall-friendly push & command client compatible with binwiederhier/ntfy."""

    def __init__(
        self,
        *,
        enabled: bool,
        base_url: str,
        alert_topic: str,
        cmd_topic: str,
        command_secret: str,
        auth_token: str = "",
        dashboard_url: str = "",
        timeout_sec: float = 3.0,
    ) -> None:
        self.enabled = enabled
        self.base_url = base_url.rstrip("/")
        self.alert_topic = alert_topic
        self.cmd_topic = cmd_topic
        self.command_secret = command_secret
        self.auth_token = auth_token
        self.dashboard_url = dashboard_url.rstrip("/")
        self.timeout_sec = timeout_sec
        self._seen_ids: set[str] = set()

    def build_alert_payload(self, card: ContextCard, now_ts: int | None = None) -> dict[str, Any]:
        """Construct an ntfy JSON publish payload with localized action buttons."""
        ts = int(time.time()) if now_ts is None else now_ts
        is_id = card.lang == "id"
        tags = ["laptop", "battery"] if card.trigger == "leave_room" else ["bell", "memo"]

        actions: list[dict[str, Any]] = []
        if self.dashboard_url:
            actions.append(
                {
                    "action": "view",
                    "label": "Buka Kartu" if is_id else "Open Card",
                    "url": f"{self.dashboard_url}/?card={card.card_id}&lang={card.lang}",
                    "clear": True,
                }
            )

        if self.cmd_topic:
            cmd_url = f"{self.base_url}/{self.cmd_topic}"
            for act_name, label_id, label_en in [
                ("snooze", "Snooze 15m", "Snooze 15m"),
                ("sleep", "Sleep Laptop", "Sleep Laptop"),
            ]:
                sig = sign_command(act_name, ts, self.command_secret)
                body = json.dumps({"action": act_name, "snooze_minutes": 15, "timestamp": ts, "signature": sig})
                actions.append(
                    {
                        "action": "http",
                        "label": label_id if is_id else label_en,
                        "url": cmd_url,
                        "method": "POST",
                        "body": body,
                        "clear": True,
                    }
                )

        return {
            "topic": self.alert_topic or "roompulse-local-demo",
            "title": card.summary.headline,
            "message": card.summary.body,
            "priority": card.prediction.recommended_ntfy_priority,
            "tags": tags,
            "actions": actions,
        }

    def publish_card(self, card: ContextCard) -> NtfyPublishResult:
        """Send card alert to ntfy if enabled; otherwise return preview payload cleanly."""
        payload = self.build_alert_payload(card)
        if not self.enabled or not self.alert_topic:
            return NtfyPublishResult(sent=False, mode="preview_only", payload=payload)

        headers = {"Content-Type": "application/json"}
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"
        req = urllib.request.Request(
            self.base_url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                ok = 200 <= resp.status < 300
                return NtfyPublishResult(sent=ok, mode="ntfy_live", payload=payload)
        except Exception as exc:
            return NtfyPublishResult(sent=False, mode="ntfy_error", payload=payload, error=str(exc))

    def parse_signed_command(self, raw_message: str, now_ts: int | None = None) -> tuple[dict[str, Any] | None, str]:
        """Validate a JSON command received via ntfy command topic."""
        try:
            data = json.loads(raw_message)
        except json.JSONDecodeError:
            return None, "invalid_json"
        action = str(data.get("action", ""))
        if action not in {"snooze", "lock", "sleep", "start_pomodoro"}:
            return None, "unsupported_action"
        ok, reason = verify_command_signature(
            action=action,
            timestamp=data.get("timestamp"),
            signature=data.get("signature"),
            secret=self.command_secret,
            now_ts=now_ts,
        )
        if not ok:
            return None, reason
        return data, "ok"

    def poll_commands(self) -> list[dict[str, Any]]:
        """Poll private ntfy command topic once (non-blocking) and return verified commands."""
        if not self.enabled or not self.cmd_topic:
            return []
        url = f"{self.base_url}/{self.cmd_topic}/json?poll=1&since=60s"
        headers = {}
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"
        req = urllib.request.Request(url, headers=headers)
        commands: list[dict[str, Any]] = []
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                for line in resp.read().decode("utf-8").splitlines():
                    if not line.strip():
                        continue
                    envelope = json.loads(line)
                    msg_id = str(envelope.get("id", ""))
                    if envelope.get("event") != "message" or msg_id in self._seen_ids:
                        continue
                    self._seen_ids.add(msg_id)
                    parsed, reason = self.parse_signed_command(str(envelope.get("message", "")))
                    if parsed and reason == "ok":
                        commands.append(parsed)
        except Exception:
            return []
        return commands
