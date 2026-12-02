from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from app.engine import AssociationEngine, OutputController
from app.ha_client import HomeAssistantClient, HomeAssistantError
from app.models import (
    AppConfig,
    Association,
    AssociationForm,
    PersistedRuntimeState,
    entity_domain,
)
from app.settings import Settings
from app.store import ConfigStore

LOGGER = logging.getLogger("tecnohead.presenca.runtime")


class Runtime:
    def __init__(
        self,
        settings: Settings,
        ha: HomeAssistantClient | None = None,
        *,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], Any] = asyncio.sleep,
        schedule_timers: bool = True,
        current_minutes: Callable[[], int] | None = None,
    ):
        self.settings = settings
        self.store = ConfigStore(settings.data_dir)
        self.ha = ha or HomeAssistantClient(settings)
        self.now = now
        self.sleep = sleep
        self.schedule_timers = schedule_timers
        self.current_minutes = current_minutes
        self.config = AppConfig()
        self.engines: dict[str, AssociationEngine] = {}
        self.catalog: dict[str, dict[str, Any]] = {}
        self.current_states: dict[str, str] = {}
        self.events: deque[dict[str, Any]] = deque(maxlen=300)
        self.ha_available = False
        self.ha_error: str | None = None
        self._stop = asyncio.Event()
        self._event_task: asyncio.Task[None] | None = None
        self._health_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self.output_controller = OutputController(
            self.ha,
            lambda: list(self.engines.values()),
            now=self.now,
            event_recorder=self.record_event,
        )

    async def start(self) -> None:
        self.config = await self.store.load()
        await self.ha.start()
        await self.refresh_entities()
        for association in self.config.associations:
            engine = self._new_engine(association, self.config.runtime.get(association.id))
            self.engines[association.id] = engine
        for engine in self.engines.values():
            await engine.initialize(self.current_states.get(engine.config.input_entity_id))
        await self.process_due()
        if self.settings.supervisor_token:
            self._event_task = asyncio.create_task(self._watch_events(), name="tecnohead-presenca-events")
            self._health_task = asyncio.create_task(self._health_loop(), name="tecnohead-presenca-health")
        await self.record_event(
            event="app_started",
            message="TecnoHead Presença iniciado",
            result="ready" if self.ha_available else "ha_unavailable",
        )

    async def stop(self) -> None:
        self._stop.set()
        for task in (self._event_task, self._health_task):
            if task and not task.done():
                task.cancel()
        for task in (self._event_task, self._health_task):
            if task:
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        for engine in self.engines.values():
            await engine.cancel()
        await self.ha.stop()

    async def refresh_entities(self) -> None:
        try:
            catalog = await self.ha.get_entity_catalog()
        except HomeAssistantError as exc:
            self.ha_available = False
            self.ha_error = str(exc)
            await self.record_event(
                level="warning",
                event="ha_unavailable",
                message=self.ha_error,
                result="offline",
            )
            return
        self.catalog = {item["entity_id"]: item for item in catalog}
        self.current_states = {item["entity_id"]: item["state"] for item in catalog}
        self.ha_available = True
        self.ha_error = None
        for item in catalog:
            if item["domain"] in {"switch", "light"}:
                self.output_controller.observe(item["entity_id"], item["state"], item["friendly_name"])

    async def handle_state_event(self, event: dict[str, Any]) -> None:
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        entity_id = data.get("entity_id")
        new_state = data.get("new_state")
        if not isinstance(entity_id, str):
            return
        raw_state = new_state.get("state") if isinstance(new_state, dict) else "unavailable"
        self.current_states[entity_id] = str(raw_state or "unknown")
        self.ha_available = True
        self.ha_error = None
        catalog_entry = self.catalog.get(entity_id, {})
        if entity_domain(entity_id) in {"switch", "light"}:
            self.output_controller.observe(
                entity_id, self.current_states[entity_id], catalog_entry.get("friendly_name")
            )
        for engine in list(self.engines.values()):
            if engine.config.input_entity_id == entity_id:
                await engine.handle_state(self.current_states[entity_id], source="event")

    async def create_association(self, payload: AssociationForm) -> dict[str, Any]:
        return await self._save_association(payload, None)

    async def update_association(self, association_id: str, payload: AssociationForm) -> dict[str, Any]:
        return await self._save_association(payload, association_id)

    async def _save_association(self, payload: AssociationForm, association_id: str | None) -> dict[str, Any]:
        self._validate_entities(payload)
        association = (
            Association(id=association_id or None, **payload.model_dump())
            if association_id
            else Association(**payload.model_dump())
        )
        if association_id and association_id not in self.engines:
            raise KeyError(association_id)
        for current in self.config.associations:
            if current.id != association.id and (
                current.input_entity_id == association.input_entity_id
                and current.output_entity_id == association.output_entity_id
            ):
                raise ValueError("o mesmo par entrada → saída já está cadastrado")
        old_engine = self.engines.get(association.id)
        old_output = old_engine.config.output_entity_id if old_engine else None
        if old_engine:
            await old_engine.cancel()
        self.config.associations = [item for item in self.config.associations if item.id != association.id]
        self.config.associations.append(association)
        engine = self._new_engine(association, None)
        self.engines[association.id] = engine
        await self.store.save(self.config.associations, self._runtime_payload())
        await engine.initialize(self.current_states.get(association.input_entity_id))
        if old_output and old_output != association.output_entity_id:
            await self.output_controller.reconcile(old_output)
        await self._persist_runtime()
        return engine.status()

    async def set_enabled(self, association_id: str, enabled: bool) -> dict[str, Any]:
        engine = self.engines.get(association_id)
        if engine is None:
            raise KeyError(association_id)
        old_output = engine.config.output_entity_id
        updated = engine.config.model_copy(update={"enabled": enabled})
        await engine.cancel()
        engine.config = updated
        for index, current in enumerate(self.config.associations):
            if current.id == association_id:
                self.config.associations[index] = updated
                break
        await self.store.save(self.config.associations, self._runtime_payload())
        if enabled:
            await engine.initialize(self.current_states.get(updated.input_entity_id))
        else:
            engine.input_state = (
                "unavailable"
                if self.current_states.get(updated.input_entity_id) in {None, "unknown", "unavailable"}
                else "off"
            )
            engine.phase = "resting" if engine.input_state == "off" else "unavailable"
            engine.deadline_at = None
        await self.output_controller.reconcile(old_output)
        await self._persist_runtime()
        return engine.status()

    async def delete_association(self, association_id: str) -> None:
        engine = self.engines.pop(association_id, None)
        if engine is None:
            raise KeyError(association_id)
        output = engine.config.output_entity_id
        await engine.cancel()
        self.config.associations = [item for item in self.config.associations if item.id != association_id]
        self.config.runtime.pop(association_id, None)
        await self.store.save(self.config.associations, self._runtime_payload())
        await self.output_controller.reconcile(output)

    async def process_due(self) -> None:
        for engine in list(self.engines.values()):
            await engine.reconcile_schedule()
            await engine.process_due()

    def entities_payload(self) -> dict[str, Any]:
        inputs = []
        outputs = []
        for item in self.catalog.values():
            payload = dict(item)
            if item["domain"] == "binary_sensor":
                inputs.append(payload)
            else:
                payload["state"] = self.output_controller.status(item["entity_id"])["state"]
                outputs.append(payload)
        return {
            "ha_available": self.ha_available,
            "error": self.ha_error,
            "inputs": sorted(inputs, key=lambda x: (x["friendly_name"].casefold(), x["entity_id"])),
            "outputs": sorted(outputs, key=lambda x: (x["friendly_name"].casefold(), x["entity_id"])),
        }

    def status(self) -> dict[str, Any]:
        output_ids = {engine.config.output_entity_id for engine in self.engines.values()}
        return {
            "app_version": self.settings.app_version,
            "ha": {"available": self.ha_available, "error": self.ha_error},
            "associations": [engine.status() for engine in self.engines.values()],
            "outputs": [self.output_controller.status(entity_id) for entity_id in sorted(output_ids)],
            "events": list(self.events)[-50:],
        }

    async def record_event(self, **data: Any) -> None:
        event = {
            "timestamp": self.now(),
            "level": data.pop("level", "info"),
            **data,
        }
        self.events.append(event)

    def _new_engine(
        self, association: Association, persisted: PersistedRuntimeState | None
    ) -> AssociationEngine:
        return AssociationEngine(
            association,
            self.output_controller,
            self._persist_runtime,
            self.record_event,
            now=self.now,
            sleep=self.sleep,
            schedule_timers=self.schedule_timers,
            persisted=persisted.model_dump() if persisted else None,
            current_minutes=self.current_minutes,
        )

    async def _watch_events(self) -> None:
        try:
            await self.ha.state_event_stream(self.handle_state_event, self._stop)
        except asyncio.CancelledError:
            raise

    async def _health_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=15.0)
            except TimeoutError:
                pass
            if self._stop.is_set():
                break
            await self.refresh_entities()
            for engine in list(self.engines.values()):
                await engine.reconcile_schedule()
                if engine.config.input_entity_id in self.current_states:
                    await engine.handle_state(
                        self.current_states[engine.config.input_entity_id], source="reconcile"
                    )
            await self.process_due()

    def _validate_entities(self, payload: AssociationForm) -> None:
        input_domain = entity_domain(payload.input_entity_id)
        output_domain = entity_domain(payload.output_entity_id)
        if input_domain != "binary_sensor" or output_domain not in {"switch", "light"}:
            raise ValueError("selecione um binary_sensor e uma saída switch/light")
        if self.catalog and payload.input_entity_id not in self.catalog:
            raise ValueError("a entidade de entrada não foi encontrada no Home Assistant")
        if self.catalog and payload.output_entity_id not in self.catalog:
            raise ValueError("a entidade de saída não foi encontrada no Home Assistant")

    def _runtime_payload(self) -> dict[str, PersistedRuntimeState]:
        return {
            key: PersistedRuntimeState.model_validate(engine.persisted_state())
            for key, engine in self.engines.items()
        }

    async def _persist_runtime(self) -> None:
        self.config.runtime = self._runtime_payload()
        await self.store.save_runtime(self.config.runtime)
