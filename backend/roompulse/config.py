"""Application configuration loaded from environment variables and optional .env file."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _load_dotenv(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


class Settings(BaseModel):
    """Runtime settings with safe local-first defaults."""

    host: str = "0.0.0.0"
    port: int = 8765
    db_path: Path = Path("data/roompulse.db")
    artifacts_dir: Path = Path("artifacts")
    data_dir: Path = Path("data")
    default_lang: Literal["id", "en"] = "id"

    # Safety guards for OS power commands (Lock / Sleep)
    dry_run: bool = True
    allow_power_actions: bool = False

    # ActivityWatch (strictly loopback-only)
    aw_base_url: str = "http://127.0.0.1:5600"

    # Presence fusion timings (seconds)
    heartbeat_interval_sec: int = 15
    debounce_enter_sec: int = 10
    leave_grace_sec: int = 60
    alert_cooldown_sec: int = 900

    # Authentication & pairing (auto-generated & persisted in SQLite when blank)
    api_token: str = ""
    command_secret: str = ""

    # ntfy transport
    ntfy_enabled: bool = False
    ntfy_base_url: str = "https://ntfy.sh"
    ntfy_alert_topic: str = ""
    ntfy_cmd_topic: str = ""
    ntfy_auth_token: str = ""
    public_dashboard_url: str = ""

    # Optional experimental adapters
    enable_velvetvoice: bool = False
    enable_olmicro: bool = False
    enable_ggwave: bool = True
    ggwave_prefer_ultrasonic: bool = True

    # Sensitive keyword redaction
    redact_keywords: list[str] = Field(
        default_factory=lambda: [
            "bitwarden",
            "1password",
            "keepass",
            "incognito",
            "inprivate",
            "bank",
            "bca",
            "mandiri",
            "bri",
            "otp",
            "password",
        ]
    )

    @classmethod
    def load(cls, env_file: Path | None = None) -> "Settings":
        """Load settings from optional .env file and ROOMPULSE_* env vars."""
        if env_file is not None:
            _load_dotenv(env_file)
        else:
            _load_dotenv(Path(".env"))

        def get(name: str, default: str = "") -> str:
            return os.environ.get(f"ROOMPULSE_{name}", default)

        lang = get("DEFAULT_LANG", "id").lower()
        if lang not in {"id", "en"}:
            lang = "id"

        redact_raw = get(
            "REDACT_KEYWORDS",
            "bitwarden,1password,keepass,incognito,inprivate,bank,bca,mandiri,bri,otp,password",
        )
        redact_list = [item.strip().lower() for item in redact_raw.split(",") if item.strip()]

        return cls(
            host=get("HOST", "0.0.0.0"),
            port=int(get("PORT", "8765")),
            db_path=Path(get("DB_PATH", "data/roompulse.db")),
            artifacts_dir=Path(get("ARTIFACTS_DIR", "artifacts")),
            data_dir=Path(get("DATA_DIR", "data")),
            default_lang=lang,  # type: ignore[arg-type]
            dry_run=_parse_bool(os.environ.get("ROOMPULSE_DRY_RUN"), True),
            allow_power_actions=_parse_bool(os.environ.get("ROOMPULSE_ALLOW_POWER_ACTIONS"), False),
            aw_base_url=get("AW_BASE_URL", "http://127.0.0.1:5600"),
            heartbeat_interval_sec=int(get("HEARTBEAT_INTERVAL_SEC", "15")),
            debounce_enter_sec=int(get("DEBOUNCE_ENTER_SEC", "10")),
            leave_grace_sec=int(get("LEAVE_GRACE_SEC", "60")),
            alert_cooldown_sec=int(get("ALERT_COOLDOWN_SEC", "900")),
            api_token=get("API_TOKEN", ""),
            command_secret=get("COMMAND_SECRET", ""),
            ntfy_enabled=_parse_bool(os.environ.get("ROOMPULSE_NTFY_ENABLED"), False),
            ntfy_base_url=get("NTFY_BASE_URL", "https://ntfy.sh").rstrip("/"),
            ntfy_alert_topic=get("NTFY_ALERT_TOPIC", ""),
            ntfy_cmd_topic=get("NTFY_CMD_TOPIC", ""),
            ntfy_auth_token=get("NTFY_AUTH_TOKEN", ""),
            public_dashboard_url=get("PUBLIC_DASHBOARD_URL", ""),
            enable_velvetvoice=_parse_bool(os.environ.get("ROOMPULSE_ENABLE_VELVETVOICE"), False),
            enable_olmicro=_parse_bool(os.environ.get("ROOMPULSE_ENABLE_OLMICRO"), False),
            enable_ggwave=_parse_bool(os.environ.get("ROOMPULSE_ENABLE_GGWAVE"), True),
            ggwave_prefer_ultrasonic=_parse_bool(
                os.environ.get("ROOMPULSE_GGWAVE_PREFER_ULTRASONIC"), True
            ),
            redact_keywords=redact_list,
        )
