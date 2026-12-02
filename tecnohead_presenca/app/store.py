from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from pathlib import Path

from app.models import AppConfig, Association, PersistedRuntimeState

LOGGER = logging.getLogger("tecnohead.presenca.store")


class ConfigStore:
    """Atomic persistence under the Home Assistant App data directory."""

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.path = data_dir / "config.json"
        self._lock = asyncio.Lock()
        self._config = AppConfig()

    async def load(self) -> AppConfig:
        async with self._lock:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            if not self.path.exists():
                self._config = AppConfig()
                await self._write_locked()
                return self._config.model_copy(deep=True)
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                self._config = self._migrate(raw)
            except (OSError, UnicodeError, TypeError, ValueError) as exc:
                LOGGER.error("configuração inválida; iniciando cadastro vazio: %s", exc)
                self._config = AppConfig()
                await self._write_locked()
            return self._config.model_copy(deep=True)

    @staticmethod
    def _migrate(raw: object) -> AppConfig:
        if not isinstance(raw, dict):
            raise ValueError("a raiz da configuração deve ser um objeto")
        data = dict(raw)
        data.setdefault("schema_version", 1)
        data.setdefault("associations", [])
        data.setdefault("runtime", {})
        data["schema_version"] = 1
        return AppConfig.model_validate(data)

    async def snapshot(self) -> AppConfig:
        async with self._lock:
            return self._config.model_copy(deep=True)

    async def save(
        self,
        associations: list[Association],
        runtime: dict[str, PersistedRuntimeState],
    ) -> AppConfig:
        async with self._lock:
            self._config = AppConfig(
                schema_version=1,
                associations=[item.model_copy(deep=True) for item in associations],
                runtime={key: value.model_copy(deep=True) for key, value in runtime.items()},
            )
            await self._write_locked()
            return self._config.model_copy(deep=True)

    async def save_runtime(self, runtime: dict[str, PersistedRuntimeState]) -> None:
        async with self._lock:
            self._config.runtime = {key: value.model_copy(deep=True) for key, value in runtime.items()}
            await self._write_locked()

    async def _write_locked(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._config.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n"
        fd, temp_name = tempfile.mkstemp(prefix="config.", suffix=".tmp", dir=self.data_dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, self.path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
