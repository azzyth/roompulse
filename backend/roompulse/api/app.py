"""RoomPulse FastAPI backend: local-first API, WebSocket events, ntfy bridge, and PWA host."""

from __future__ import annotations

import asyncio
import hmac
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from roompulse import __version__
from roompulse.collectors.activitywatch import ActivityWatchCollector
from roompulse.config import Settings
from roompulse.ml.predictor import HabitPredictor
from roompulse.nlp.olmicro_adapter import OlmicroOptionalAdapter
from roompulse.nlp.summarizer import ContextSummarizer
from roompulse.os_probe import MockOSProbe, OSProbe, create_os_probe
from roompulse.presence.fusion import PresenceFusionEngine
from roompulse.presence.ggwave_bridge import GGWaveBridge
from roompulse.schemas import (
    ActionRequest,
    ContextCard,
    HealthResponse,
    HeartbeatRequest,
    LangCode,
    SimulateRequest,
    TodoCreate,
    TodoItem,
    TodoUpdate,
    TriggerType,
)
from roompulse.storage import LocalStore
from roompulse.transport.ntfy_client import NtfyClient
from roompulse.transport.pairing import build_pairing_payload, render_qr_svg, verify_command_signature
from roompulse.tts.voice_nudge import VoiceNudgeAdapter


class WebSocketHub:
    """Broadcasts live state and Notion context cards to connected PWA tabs."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def broadcast(self, event_type: str, payload: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        message = {"type": event_type, "data": payload}
        for ws in list(self._clients):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)


class RoomPulseRuntime:
    """Holds all wired local-first services for a single RoomPulse instance."""

    def __init__(self, settings: Settings, os_probe: OSProbe | None = None) -> None:
        self.settings = settings
        self.store = LocalStore(settings.db_path)
        self.api_token = self.store.get_or_create_secret("api_token", override=settings.api_token)
        self.command_secret = self.store.get_or_create_secret(
            "command_secret", override=settings.command_secret
        )
        self.ntfy_alert_topic = self.store.get_or_create_secret(
            "ntfy_alert_topic",
            override=settings.ntfy_alert_topic or f"roompulse-alert-{uuid.uuid4().hex[:10]}",
        )
        self.ntfy_cmd_topic = self.store.get_or_create_secret(
            "ntfy_cmd_topic",
            override=settings.ntfy_cmd_topic or f"roompulse-cmd-{uuid.uuid4().hex[:10]}",
        )

        self.os_probe = os_probe or create_os_probe(settings)
        self.aw_collector = ActivityWatchCollector(
            base_url=settings.aw_base_url,
            redact_keywords=settings.redact_keywords,
        )
        self.fusion = PresenceFusionEngine(
            debounce_enter_sec=settings.debounce_enter_sec,
            heartbeat_timeout_sec=max(settings.heartbeat_interval_sec * 3, 30),
            leave_grace_sec=settings.leave_grace_sec,
            alert_cooldown_sec=settings.alert_cooldown_sec,
        )
        self.ggwave = GGWaveBridge()
        self.olmicro = OlmicroOptionalAdapter(enabled=settings.enable_olmicro)
        self.summarizer = ContextSummarizer(olmicro=self.olmicro)
        self.tts = VoiceNudgeAdapter(enable_velvetvoice=settings.enable_velvetvoice)
        self.predictor = HabitPredictor(
            artifacts_dir=settings.artifacts_dir,
            data_dir=settings.data_dir,
        )
        self.pairing = build_pairing_payload(
            port=settings.port,
            api_token=self.api_token,
            ntfy_base_url=settings.ntfy_base_url,
            ntfy_alert_topic=self.ntfy_alert_topic,
            ntfy_cmd_topic=self.ntfy_cmd_topic,
            public_dashboard_url=settings.public_dashboard_url,
        )
        self.ntfy = NtfyClient(
            enabled=settings.ntfy_enabled,
            base_url=settings.ntfy_base_url,
            alert_topic=self.ntfy_alert_topic,
            cmd_topic=self.ntfy_cmd_topic,
            command_secret=self.command_secret,
            auth_token=settings.ntfy_auth_token,
            dashboard_url=self.pairing["dashboard_url"],
        )
        self.ws_hub = WebSocketHub()
        self.last_card: ContextCard | None = None
        self.last_ntfy_preview: dict[str, Any] | None = None
        self._seed_default_todos()

    def _seed_default_todos(self) -> None:
        if not self.store.list_todos():
            self.store.add_todo("Rapikan sitasi Bab 3 sebelum jam 22:00", context_tag="docs")
            self.store.add_todo("Review hasil metrik Habit Predictor (PR-AUC & ECE)", context_tag="coding")

    def build_context_card(
        self,
        *,
        trigger: TriggerType = "manual_check",
        lang: LangCode | None = None,
    ) -> ContextCard:
        effective_lang: LangCode = lang or self.settings.default_lang
        status = self.os_probe.get_status()
        events = self.aw_collector.fetch_recent_events(minutes=45, fallback_status=status)
        summary, voice_text = self.summarizer.summarize(
            status=status,
            events=events,
            trigger=trigger,
            lang=effective_lang,
        )
        now = status.timestamp
        feature_record = {
            "hour": now.hour,
            "is_weekend": 1 if now.weekday() >= 5 else 0,
            "trigger": "leave_room" if trigger == "leave_room" else "enter_room",
            "battery_percent": status.battery_percent,
            "is_plugged": 1 if status.is_plugged else 0,
            "idle_minutes": round(status.idle_seconds / 60.0, 1),
            "open_tabs_count": max(status.open_tabs_count, len(events)),
            "recent_snoozes_24h": self.store.count_recent_snoozes(hours=24),
            "same_room_verified": 1 if self.fusion.verified_same_room else 0,
            "category": summary.category,
        }
        prediction = self.predictor.predict(feature_record)
        card = ContextCard(
            card_id=uuid.uuid4().hex[:12],
            lang=effective_lang,
            presence_state=self.fusion.state,
            trigger=trigger,
            verified_same_room=self.fusion.verified_same_room,
            verification_method=self.fusion.verification_method,
            system=status,
            summary=summary,
            prediction=prediction,
            voice_nudge_text=voice_text,
            dry_run=self.settings.dry_run,
        )
        self.last_card = card
        return card

    async def emit_card_if_needed(self, card: ContextCard, *, publish_ntfy: bool) -> dict[str, Any] | None:
        ntfy_res = self.ntfy.publish_card(card) if publish_ntfy else None
        if ntfy_res is not None:
            self.last_ntfy_preview = {
                "sent": ntfy_res.sent,
                "mode": ntfy_res.mode,
                "error": ntfy_res.error,
                "payload": ntfy_res.payload,
            }
        await self.ws_hub.broadcast(
            "context_card",
            {
                "card": card.model_dump(mode="json"),
                "ntfy": self.last_ntfy_preview,
            },
        )
        return self.last_ntfy_preview

    async def execute_action(self, req: ActionRequest) -> dict[str, Any]:
        status = self.os_probe.get_status()
        trigger = req.trigger or (self.last_card.trigger if self.last_card else "manual_check")
        category = self.last_card.summary.category if self.last_card else "docs"
        features_snapshot = {
            "battery_percent": status.battery_percent,
            "is_plugged": status.is_plugged,
            "idle_seconds": status.idle_seconds,
            "category": category,
        }

        if req.action == "snooze":
            self.fusion.snooze(req.snooze_minutes)
            self.store.log_feedback(req.card_id, trigger, "snooze", 0, features_snapshot)
            self.store.log_action_audit("snooze", "executed", True, f"Snoozed alerts for {req.snooze_minutes}m")
            result = {
                "ok": True,
                "action": "snooze",
                "snooze_minutes": req.snooze_minutes,
                "message_id": f"Oke, nanti diingatkan lagi {req.snooze_minutes} menit.",
                "message_en": f"Got it — I'll check back in {req.snooze_minutes} minutes.",
            }
        elif req.action == "start_pomodoro":
            self.store.log_feedback(req.card_id, trigger, "start_pomodoro", 1, features_snapshot)
            self.store.log_action_audit("start_pomodoro", "executed", True, "Started 25-min focus sprint")
            result = {
                "ok": True,
                "action": "start_pomodoro",
                "duration_minutes": 25,
                "message_id": "Sesi fokus 25 menit dimulai. Semangat!",
                "message_en": "25-minute focus block started. You've got this.",
            }
        elif req.action in {"feedback_helpful", "feedback_dismiss"}:
            positive = 1 if req.action == "feedback_helpful" else 0
            self.store.log_feedback(req.card_id, trigger, req.action, positive, features_snapshot)
            result = {"ok": True, "action": req.action, "label_positive": positive}
        elif req.action == "lock":
            power = self.os_probe.lock_screen()
            self.store.log_feedback(req.card_id, trigger, "lock", 1, features_snapshot)
            self.store.log_action_audit(power.action, power.mode, power.executed, power.message)
            result = {"ok": True, **power.model_dump()}
        elif req.action == "sleep":
            power = self.os_probe.sleep_machine()
            self.store.log_feedback(req.card_id, trigger, "sleep", 1, features_snapshot)
            self.store.log_action_audit(power.action, power.mode, power.executed, power.message)
            result = {"ok": True, **power.model_dump()}
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported action: {req.action}")

        await self.ws_hub.broadcast("action_result", result)
        return result


def create_app(
    settings: Settings | None = None,
    os_probe: OSProbe | None = None,
    enable_background_loop: bool = True,
) -> FastAPI:
    cfg = settings or Settings.load()
    runtime = RoomPulseRuntime(cfg, os_probe=os_probe)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        task: asyncio.Task[None] | None = None
        if enable_background_loop:
            async def _background_tick() -> None:
                while True:
                    await asyncio.sleep(10)
                    tr = runtime.fusion.on_tick()
                    if tr.trigger == "leave_room" and tr.should_emit_alert:
                        card = runtime.build_context_card(trigger="leave_room")
                        runtime.store.log_presence_event(
                            "leave_room",
                            tr.prev_state,
                            tr.new_state,
                            tr.verification_method,
                            {"card_id": card.card_id, "prob": card.prediction.probability},
                        )
                        await runtime.emit_card_if_needed(card, publish_ntfy=True)
                    # Poll private ntfy command topic if live ntfy enabled
                    for cmd in runtime.ntfy.poll_commands():
                        await runtime.execute_action(ActionRequest(**cmd))

            task = asyncio.create_task(_background_tick())
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    app = FastAPI(
        title="RoomPulse Local Agent",
        version=__version__,
        description="Local-first CPU-only proximity alarm with Notion-style context cards and Habit ML.",
        lifespan=lifespan,
    )
    app.state.runtime = runtime

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def require_auth(
        authorization: str | None = Header(default=None),
        token: str | None = Query(default=None),
    ) -> None:
        supplied = ""
        if authorization and authorization.lower().startswith("bearer "):
            supplied = authorization[7:].strip()
        elif token:
            supplied = token.strip()
        if not supplied or not hmac.compare_digest(supplied, runtime.api_token):
            raise HTTPException(status_code=401, detail="Invalid or missing RoomPulse Bearer token.")

    @app.get("/api/v1/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        aw_ok = runtime.aw_collector.ping()
        return HealthResponse(
            version=__version__,
            os_probe=runtime.os_probe.name,
            activitywatch_connected=aw_ok,
            ggwave_native=runtime.ggwave.is_native_available,
            velvetvoice_enabled=runtime.settings.enable_velvetvoice,
            olmicro_enabled=runtime.settings.enable_olmicro,
            dry_run=runtime.settings.dry_run,
            allow_power_actions=runtime.settings.allow_power_actions,
            presence_state=runtime.fusion.state,
            model_loaded=runtime.predictor.model_name,
            details={
                "tts_backend": runtime.tts.backend_name,
                "ntfy_enabled": runtime.settings.ntfy_enabled,
                "snoozed": runtime.fusion.is_snoozed(),
            },
        )

    @app.get("/api/v1/pairing")
    def get_pairing() -> dict[str, Any]:
        return {
            **runtime.pairing,
            "dry_run": runtime.settings.dry_run,
            "allow_power_actions": runtime.settings.allow_power_actions,
            "qr_svg_url": "/api/v1/pairing/qr.svg",
        }

    @app.get("/api/v1/pairing/qr.svg")
    def get_pairing_qr() -> Response:
        url = f"{runtime.pairing['dashboard_url']}/?token={runtime.api_token}"
        svg = render_qr_svg(url)
        return Response(content=svg, media_type="image/svg+xml")

    @app.get("/api/v1/card/current", response_model=ContextCard)
    def get_current_card(
        lang: LangCode = Query(default=runtime.settings.default_lang),
        _: None = Depends(require_auth),
    ) -> ContextCard:
        trigger: TriggerType = "leave_room" if runtime.fusion.state == "away" else "enter_room"
        if runtime.last_card and runtime.last_card.lang == lang:
            return runtime.last_card
        return runtime.build_context_card(trigger=trigger, lang=lang)

    @app.post("/api/v1/presence/heartbeat")
    async def post_heartbeat(
        req: HeartbeatRequest,
        lang: LangCode = Query(default=runtime.settings.default_lang),
        _: None = Depends(require_auth),
    ) -> dict[str, Any]:
        gg_ok = False
        gg_mode = req.ggwave_mode
        if req.ggwave_token:
            gg_ok, verified_mode = runtime.ggwave.verify_token(req.ggwave_token)
            if verified_mode:
                gg_mode = verified_mode

        tr = runtime.fusion.on_heartbeat(ggwave_verified=gg_ok, ggwave_mode=gg_mode)
        card: ContextCard | None = None
        ntfy_info: dict[str, Any] | None = None

        if tr.trigger == "enter_room":
            card = runtime.build_context_card(trigger="enter_room", lang=lang)
            runtime.store.log_presence_event(
                "enter_room",
                tr.prev_state,
                tr.new_state,
                tr.verification_method,
                {
                    "device_id": req.device_id,
                    "ggwave_verified": gg_ok,
                    "alert_emitted": tr.should_emit_alert,
                    "suppressed": tr.suppressed_reason,
                },
            )
            if tr.should_emit_alert:
                ntfy_info = await runtime.emit_card_if_needed(card, publish_ntfy=True)
        elif gg_ok:
            card = runtime.build_context_card(trigger="manual_check", lang=lang)
            await runtime.emit_card_if_needed(card, publish_ntfy=False)

        return {
            "prev_state": tr.prev_state,
            "state": tr.new_state,
            "trigger": tr.trigger,
            "alert_emitted": tr.should_emit_alert,
            "suppressed_reason": tr.suppressed_reason,
            "verified_same_room": tr.verified_same_room,
            "verification_method": tr.verification_method,
            "card": card.model_dump(mode="json") if card else None,
            "ntfy": ntfy_info,
        }

    @app.post("/api/v1/presence/tick")
    async def post_tick(
        lang: LangCode = Query(default=runtime.settings.default_lang),
        _: None = Depends(require_auth),
    ) -> dict[str, Any]:
        tr = runtime.fusion.on_tick()
        card: ContextCard | None = None
        ntfy_info: dict[str, Any] | None = None
        if tr.trigger == "leave_room":
            card = runtime.build_context_card(trigger="leave_room", lang=lang)
            runtime.store.log_presence_event(
                "leave_room",
                tr.prev_state,
                tr.new_state,
                tr.verification_method,
                {"alert_emitted": tr.should_emit_alert, "suppressed": tr.suppressed_reason},
            )
            if tr.should_emit_alert:
                ntfy_info = await runtime.emit_card_if_needed(card, publish_ntfy=True)
        return {
            "prev_state": tr.prev_state,
            "state": tr.new_state,
            "trigger": tr.trigger,
            "alert_emitted": tr.should_emit_alert,
            "card": card.model_dump(mode="json") if card else None,
            "ntfy": ntfy_info,
        }

    @app.post("/api/v1/presence/simulate")
    async def post_simulate(
        req: SimulateRequest,
        _: None = Depends(require_auth),
    ) -> dict[str, Any]:
        """Interactive portfolio demo simulator — updates MockOSProbe & triggers fusion cleanly."""
        probe = runtime.os_probe
        if req.scenario == "enter_room":
            if isinstance(probe, MockOSProbe):
                probe.set_state(
                    battery_percent=42,
                    is_plugged=False,
                    idle_seconds=840,
                    is_awake=True,
                    active_app="WINWORD.EXE",
                    active_title="Draft_Bab3_Skripsi_Revisi2.docx - Microsoft Word",
                    open_tabs_count=9,
                )
            tr = runtime.fusion.force_demo_transition("enter_room", verified_same_room=False, method="simulator")
            trigger: TriggerType = "enter_room"
        elif req.scenario == "leave_room":
            if isinstance(probe, MockOSProbe):
                probe.set_state(
                    battery_percent=36,
                    is_plugged=False,
                    idle_seconds=1080,
                    is_awake=True,
                    active_app="Code.exe",
                    active_title="roompulse — train_eval.py - Visual Studio Code",
                    open_tabs_count=8,
                )
            tr = runtime.fusion.force_demo_transition("leave_room", verified_same_room=False, method="simulator")
            trigger = "leave_room"
        elif req.scenario == "low_battery_away":
            if isinstance(probe, MockOSProbe):
                probe.set_state(
                    battery_percent=18,
                    is_plugged=False,
                    idle_seconds=1620,
                    is_awake=True,
                    active_app="chrome.exe",
                    active_title="Overleaf — Laporan Akhir Machine Learning",
                    open_tabs_count=14,
                )
            tr = runtime.fusion.force_demo_transition("leave_room", verified_same_room=False, method="simulator")
            trigger = "leave_room"
        elif req.scenario == "late_night_study":
            if isinstance(probe, MockOSProbe):
                probe.set_state(
                    battery_percent=58,
                    is_plugged=True,
                    idle_seconds=360,
                    is_awake=True,
                    active_app="Code.exe",
                    active_title="skripsi_experiment.ipynb - Jupyter Notebook",
                    open_tabs_count=11,
                )
            tr = runtime.fusion.force_demo_transition("enter_room", verified_same_room=True, method="ggwave_ultrasonic")
            trigger = "enter_room"
        elif req.scenario == "ggwave_verify":
            tr = runtime.fusion.force_demo_transition("enter_room", verified_same_room=True, method="ggwave_ultrasonic")
            trigger = "enter_room"
        else:  # media_chill
            if isinstance(probe, MockOSProbe):
                probe.set_state(
                    battery_percent=84,
                    is_plugged=True,
                    idle_seconds=180,
                    is_awake=True,
                    active_app="chrome.exe",
                    active_title="Lo-fi Hip Hop Radio - YouTube",
                    open_tabs_count=2,
                )
            tr = runtime.fusion.force_demo_transition("enter_room", verified_same_room=False, method="simulator")
            trigger = "enter_room"

        card = runtime.build_context_card(trigger=trigger, lang=req.lang)
        runtime.store.log_presence_event(
            f"sim:{req.scenario}",
            tr.prev_state,
            tr.new_state,
            tr.verification_method,
            {"card_id": card.card_id, "priority": card.prediction.recommended_ntfy_priority},
        )
        ntfy_info = await runtime.emit_card_if_needed(card, publish_ntfy=True)
        return {
            "scenario": req.scenario,
            "state": runtime.fusion.state,
            "card": card.model_dump(mode="json"),
            "ntfy": ntfy_info,
        }

    @app.post("/api/v1/action")
    async def post_action(
        req: ActionRequest,
        authorization: str | None = Header(default=None),
        token: str | None = Query(default=None),
    ) -> dict[str, Any]:
        # Accept either valid Bearer token OR valid HMAC-signed command (from ntfy action button)
        bearer_ok = False
        supplied = ""
        if authorization and authorization.lower().startswith("bearer "):
            supplied = authorization[7:].strip()
        elif token:
            supplied = token.strip()
        if supplied and hmac.compare_digest(supplied, runtime.api_token):
            bearer_ok = True

        if not bearer_ok:
            sig_ok, reason = verify_command_signature(
                action=req.action,
                timestamp=req.timestamp,
                signature=req.signature,
                secret=runtime.command_secret,
            )
            if not sig_ok:
                raise HTTPException(status_code=401, detail=f"Unauthorized action: {reason}")

        return await runtime.execute_action(req)

    @app.get("/api/v1/ggwave/beacon")
    def issue_ggwave_beacon(
        mode: str = Query(default="ultrasonic", pattern="^(ultrasonic|audible)$"),
        _: None = Depends(require_auth),
    ) -> dict[str, Any]:
        record = runtime.ggwave.issue_token(mode=mode)  # type: ignore[arg-type]
        return {
            "token": record.token,
            "mode": record.mode,
            "ttl_seconds": runtime.ggwave.token_ttl_sec,
            "native_ggwave": record.native_ggwave,
            "wav_url": f"/api/v1/ggwave/beacon.wav?token={record.token}&mode={record.mode}&token_auth={runtime.api_token}",
        }

    @app.get("/api/v1/ggwave/beacon.wav")
    def get_ggwave_beacon_wav(
        beacon_token: str = Query(alias="token"),
        mode: str = Query(default="ultrasonic", pattern="^(ultrasonic|audible)$"),
        token_auth: str | None = Query(default=None),
        authorization: str | None = Header(default=None),
    ) -> Response:
        require_auth(authorization=authorization, token=token_auth)
        wav_bytes = runtime.ggwave.encode_wav(beacon_token, mode=mode)  # type: ignore[arg-type]
        return Response(content=wav_bytes, media_type="audio/wav")

    @app.post("/api/v1/tts/nudge")
    def post_tts_nudge(
        lang: LangCode = Query(default=runtime.settings.default_lang),
        text: str | None = Query(default=None),
        _: None = Depends(require_auth),
    ) -> dict[str, Any]:
        if not text:
            card = runtime.last_card or runtime.build_context_card(trigger="enter_room", lang=lang)
            text = card.voice_nudge_text
        res = runtime.tts.synthesize(text=text, lang=lang)
        return {
            "mode": res.mode,
            "text": res.text,
            "lang_tag": res.lang_tag,
            "audio_base64": res.audio_base64,
            "mime_type": res.mime_type,
            "note": res.note,
        }

    @app.get("/api/v1/ml/report")
    def get_ml_report(_: None = Depends(require_auth)) -> dict[str, Any]:
        return runtime.predictor.get_eval_report()

    @app.get("/api/v1/events")
    def get_events(limit: int = Query(default=20, ge=1, le=100), _: None = Depends(require_auth)) -> dict[str, Any]:
        return {"events": runtime.store.list_presence_events(limit=limit)}

    @app.get("/api/v1/audit")
    def get_audit(limit: int = Query(default=20, ge=1, le=100), _: None = Depends(require_auth)) -> dict[str, Any]:
        return {"audit": runtime.store.list_action_audit(limit=limit)}

    @app.get("/api/v1/todos", response_model=list[TodoItem])
    def list_todos(_: None = Depends(require_auth)) -> list[TodoItem]:
        return runtime.store.list_todos()

    @app.post("/api/v1/todos", response_model=TodoItem)
    def create_todo(body: TodoCreate, _: None = Depends(require_auth)) -> TodoItem:
        return runtime.store.add_todo(body.text, context_tag=body.context_tag)

    @app.patch("/api/v1/todos/{todo_id}", response_model=TodoItem)
    def patch_todo(todo_id: str, body: TodoUpdate, _: None = Depends(require_auth)) -> TodoItem:
        updated = runtime.store.update_todo(todo_id, text=body.text, done=body.done)
        if not updated:
            raise HTTPException(status_code=404, detail="Todo not found.")
        return updated

    @app.delete("/api/v1/todos/{todo_id}")
    def remove_todo(todo_id: str, _: None = Depends(require_auth)) -> dict[str, bool]:
        deleted = runtime.store.delete_todo(todo_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Todo not found.")
        return {"deleted": True}

    @app.websocket("/ws/events")
    async def ws_events(ws: WebSocket, token: str = Query(default="")) -> None:
        if not token or not hmac.compare_digest(token, runtime.api_token):
            await ws.close(code=4401)
            return
        await runtime.ws_hub.connect(ws)
        try:
            card = runtime.last_card or runtime.build_context_card(trigger="enter_room")
            await ws.send_json({"type": "hello", "data": {"card": card.model_dump(mode="json")}})
            while True:
                _ = await ws.receive_text()
        except WebSocketDisconnect:
            runtime.ws_hub.disconnect(ws)
        except Exception:
            runtime.ws_hub.disconnect(ws)

    # Serve zero-build / built PWA frontend when present
    repo_root = Path(__file__).resolve().parents[3]
    frontend_dir = repo_root / "frontend"
    dist_dir = frontend_dir / "dist"
    static_root = dist_dir if (dist_dir / "index.html").is_file() else frontend_dir / "public"
    if static_root.is_dir():
        app.mount("/assets", StaticFiles(directory=static_root), name="pwa-assets")

        @app.get("/", include_in_schema=False)
        def serve_index() -> FileResponse:
            return FileResponse(static_root / "index.html")

        @app.get("/manifest.webmanifest", include_in_schema=False)
        def serve_manifest() -> FileResponse:
            return FileResponse(static_root / "manifest.webmanifest", media_type="application/manifest+json")

        @app.get("/sw.js", include_in_schema=False)
        def serve_sw() -> FileResponse:
            return FileResponse(static_root / "sw.js", media_type="application/javascript")

    return app


app = create_app()


def main() -> None:
    import uvicorn

    cfg = Settings.load()
    uvicorn.run("roompulse.api.app:app", host=cfg.host, port=cfg.port, reload=False)
