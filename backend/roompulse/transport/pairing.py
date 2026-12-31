"""Bearer token auth, HMAC command anti-replay signing, and LAN QR pairing helpers."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import socket
import time
from typing import Any


def detect_local_lan_ip() -> str:
    """Best-effort LAN IPv4 address for local Wi-Fi QR pairing (no outbound traffic sent)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 80))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    finally:
        sock.close()
    return "127.0.0.1"


def sign_command(action: str, timestamp: int, secret: str) -> str:
    """Compute hex HMAC-SHA256 signature for remote commands."""
    msg = f"{action}:{timestamp}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_command_signature(
    *,
    action: str,
    timestamp: int | None,
    signature: str | None,
    secret: str,
    max_skew_sec: int = 60,
    now_ts: int | None = None,
) -> tuple[bool, str]:
    """Verify HMAC signature and anti-replay timestamp window."""
    if timestamp is None or not signature:
        return False, "missing_signature_or_timestamp"
    current = int(time.time()) if now_ts is None else now_ts
    if abs(current - timestamp) > max_skew_sec:
        return False, "timestamp_expired"
    expected = sign_command(action, timestamp, secret)
    if not hmac.compare_digest(expected, signature.strip().lower()):
        return False, "invalid_signature"
    return True, "ok"


def build_pairing_payload(
    *,
    port: int,
    api_token: str,
    ntfy_base_url: str,
    ntfy_alert_topic: str,
    ntfy_cmd_topic: str,
    public_dashboard_url: str = "",
) -> dict[str, Any]:
    lan_ip = detect_local_lan_ip()
    dashboard_url = public_dashboard_url.rstrip("/") if public_dashboard_url else f"http://{lan_ip}:{port}"
    return {
        "dashboard_url": dashboard_url,
        "lan_url": f"http://{lan_ip}:{port}",
        "api_token": api_token,
        "ntfy_base_url": ntfy_base_url,
        "ntfy_alert_topic": ntfy_alert_topic,
        "ntfy_cmd_topic": ntfy_cmd_topic,
        "ntfy_subscribe_url": f"{ntfy_base_url.rstrip('/')}/{ntfy_alert_topic}" if ntfy_alert_topic else "",
    }


def render_qr_svg(data: str) -> str:
    """Render a scannable QR SVG using `qrcode` if installed, else a clean deterministic fallback SVG."""
    try:
        import qrcode  # type: ignore[import-not-found]
        import qrcode.image.svg  # type: ignore[import-not-found]

        img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage)
        buf = io.BytesIO()
        img.save(buf)
        return buf.getvalue().decode("utf-8")
    except Exception:
        # Lightweight deterministic visual matrix fallback when qrcode package is absent
        digest = hashlib.sha256(data.encode("utf-8")).digest()
        size = 21
        cells = []
        for r in range(size):
            for c in range(size):
                in_finder = (
                    (r < 7 and c < 7)
                    or (r < 7 and c >= size - 7)
                    or (r >= size - 7 and c < 7)
                )
                bit = digest[(r * size + c) % len(digest)] & (1 << ((r + c) % 8))
                fill = False
                if in_finder:
                    lr = r if r < 7 else r - (size - 7)
                    lc = c if c < 7 else c - (size - 7)
                    fill = lr in {0, 6} or lc in {0, 6} or (2 <= lr <= 4 and 2 <= lc <= 4)
                else:
                    fill = bool(bit)
                if fill:
                    cells.append(f'<rect x="{c + 2}" y="{r + 2}" width="1" height="1" fill="#191919"/>')
        payload_esc = json.dumps(data[:40])
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size + 4} {size + 4}" '
            f'role="img" aria-label="RoomPulse Pairing QR {payload_esc}">'
            f'<rect width="100%" height="100%" fill="#FFFFFF"/>'
            + "".join(cells)
            + "</svg>"
        )
