"""Integration tests for RoomPulse FastAPI endpoints, auth, simulator, todos, and WebSocket."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from roompulse.api.app import create_app
from roompulse.config import Settings


async def _asgi_request(
    app: Any,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """Minimal zero-dependency ASGI caller (no httpx required for CI)."""
    raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
    path_only, _, query = path.partition("?")
    req_headers = [(b"host", b"testserver")]
    if body is not None:
        req_headers.append((b"content-type", b"application/json"))
    for k, v in (headers or {}).items():
        req_headers.append((k.lower().encode("ascii"), v.encode("ascii")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path_only,
        "raw_path": path_only.encode("ascii"),
        "query_string": query.encode("ascii"),
        "headers": req_headers,
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }

    sent = False
    status_code = 500
    resp_headers: dict[str, str] = {}
    chunks: list[bytes] = []

    disconnect_event = asyncio.Event()

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": raw_body, "more_body": False}
        await disconnect_event.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = int(message["status"])
            for k, v in message.get("headers", []):
                resp_headers[k.decode("latin1").lower()] = v.decode("latin1")
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    return status_code, resp_headers, b"".join(chunks)


def _make_test_app(tmp_path: Path):
    cfg = Settings(
        db_path=tmp_path / "roompulse.db",
        artifacts_dir=tmp_path / "artifacts",
        data_dir=tmp_path / "data",
        api_token="test-bearer-token",
        command_secret="test-cmd-secret",
        dry_run=True,
        allow_power_actions=False,
    )
    return create_app(settings=cfg, enable_background_loop=False)


def test_health_auth_simulate_action_and_todos(tmp_path: Path) -> None:
    app = _make_test_app(tmp_path)
    auth = {"Authorization": "Bearer test-bearer-token"}

    async def scenario() -> None:
        # 1. Health endpoint is accessible
        code, _, raw = await _asgi_request(app, "GET", "/api/v1/health")
        assert code == 200
        health = json.loads(raw)
        assert health["status"] == "ok"
        assert health["dry_run"] is True

        # 2. Protected endpoint rejects unauthenticated call
        code_unauth, _, _ = await _asgi_request(app, "GET", "/api/v1/card/current")
        assert code_unauth == 401

        # 3. Simulate enter_room in Bahasa Indonesia
        code_sim, _, raw_sim = await _asgi_request(
            app, "POST", "/api/v1/presence/simulate", headers=auth, body={"scenario": "enter_room", "lang": "id"}
        )
        assert code_sim == 200
        sim_data = json.loads(raw_sim)
        assert sim_data["state"] == "in_room"
        assert sim_data["card"]["lang"] == "id"
        assert sim_data["ntfy"]["payload"]["actions"]

        # 4. Sleep action respects DRY_RUN
        code_act, _, raw_act = await _asgi_request(
            app, "POST", "/api/v1/action", headers=auth, body={"action": "sleep"}
        )
        assert code_act == 200
        act_data = json.loads(raw_act)
        assert act_data["executed"] is False
        assert act_data["mode"] == "dry_run"

        # 5. ggwave beacon issuance + WAV download
        code_b, _, raw_b = await _asgi_request(app, "GET", "/api/v1/ggwave/beacon?mode=ultrasonic", headers=auth)
        assert code_b == 200
        beacon = json.loads(raw_b)
        code_wav, hdrs_wav, wav_bytes = await _asgi_request(
            app, "GET", f"/api/v1/ggwave/beacon.wav?token={beacon['token']}&mode=ultrasonic", headers=auth
        )
        assert code_wav == 200
        assert hdrs_wav["content-type"] == "audio/wav"
        assert wav_bytes[:4] == b"RIFF"

        # 6. Todos CRUD
        code_t, _, raw_t = await _asgi_request(
            app, "POST", "/api/v1/todos", headers=auth, body={"text": "Cek ulang Bab 3", "context_tag": "docs"}
        )
        assert code_t == 200
        todo = json.loads(raw_t)
        code_p, _, raw_p = await _asgi_request(
            app, "PATCH", f"/api/v1/todos/{todo['id']}", headers=auth, body={"done": True}
        )
        assert code_p == 200 and json.loads(raw_p)["done"] is True
        code_d, _, _ = await _asgi_request(app, "DELETE", f"/api/v1/todos/{todo['id']}", headers=auth)
        assert code_d == 200

        # 7. Pairing QR SVG + PWA index
        code_qr, hdrs_qr, svg = await _asgi_request(app, "GET", "/api/v1/pairing/qr.svg")
        assert code_qr == 200 and "svg" in hdrs_qr["content-type"] and b"<svg" in svg
        code_idx, _, html = await _asgi_request(app, "GET", "/")
        assert code_idx == 200 and b"RoomPulse" in html

    asyncio.run(scenario())
