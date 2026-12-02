from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _supervisor_token() -> str | None:
    token = os.getenv("SUPERVISOR_TOKEN")
    if token:
        return token
    for path in (
        Path("/var/run/s6/container_environment/SUPERVISOR_TOKEN"),
        Path("/run/s6/container_environment/SUPERVISOR_TOKEN"),
    ):
        try:
            value = path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            continue
        if value:
            return value
    return None


def _bool_env(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    app_version: str = "0.2.1"
    app_host: str = "0.0.0.0"
    app_port: int = 8099
    data_dir: Path = Path("/data")
    supervisor_token: str | None = None
    core_api_url: str = "http://supervisor/core/api"
    core_ws_url: str = "ws://supervisor/core/websocket"
    ha_request_timeout: float = 12.0
    enforce_ingress: bool = True


def load_settings() -> Settings:
    return Settings(
        app_version=os.getenv("APP_VERSION", "0.2.1"),
        app_host=os.getenv("APP_HOST", "0.0.0.0"),
        app_port=int(os.getenv("APP_PORT", "8099")),
        data_dir=Path(os.getenv("APP_DATA_DIR", "/data")),
        supervisor_token=_supervisor_token(),
        core_api_url=os.getenv("HA_CORE_API_URL", "http://supervisor/core/api").rstrip("/"),
        core_ws_url=os.getenv("HA_CORE_WS_URL", "ws://supervisor/core/websocket"),
        ha_request_timeout=float(os.getenv("HA_REQUEST_TIMEOUT", "12")),
        enforce_ingress=_bool_env("APP_ENFORCE_INGRESS", True),
    )
