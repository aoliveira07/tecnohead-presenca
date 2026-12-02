from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

from app.ha_client import HomeAssistantClient, HomeAssistantError
from app.models import Association, entity_domain

LOGGER = logging.getLogger("tecnohead.presenca.engine")

ACTIVE_STATES = {"on", "active", "high", "true", "1"}
INACTIVE_STATES = {"off", "inactive", "low", "false", "0"}
UNAVAILABLE_STATES = {"unknown", "unavailable", "none", ""}


def normalize_input_state(value: str | None) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in ACTIVE_STATES:
        return "on"
    if normalized in INACTIVE_STATES:
        return "off"
    if normalized in UNAVAILABLE_STATES:
        return "unavailable"
    return "unavailable"


def clock_minutes(value: str) -> int:
    hour, minute = (int(part) for part in value.split(":", 1))
    return hour * 60 + minute


def local_minutes(timestamp: float) -> int:
    current = time.localtime(timestamp)
    return current.tm_hour * 60 + current.tm_min


def schedule_window_active(
    enabled: bool,
    start: str,
    end: str,
    current_minute: int,
) -> bool:
    """Return whether a daily schedule permits a new activation right now."""

    if not enabled:
        return True
    start_minute = clock_minutes(start)
    end_minute = clock_minutes(end)
    current_minute %= 24 * 60
    if start_minute == end_minute:
        return True
    if start_minute < end_minute:
        return start_minute <= current_minute < end_minute
    return current_minute >= start_minute or current_minute < end_minute


class OutputController:
    """Serializes decisions for each shared output entity."""

    def __init__(
        self,
        ha: HomeAssistantClient,
        engines: Callable[[], list[AssociationEngine]],
        now: Callable[[], float] = time.time,
        event_recorder: Callable[..., Awaitable[None]] | None = None,
    ):
        self.ha = ha
        self.engines = engines
        self.now = now
        self.event_recorder = event_recorder
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.observed: dict[str, dict[str, Any]] = {}
        self.commands: dict[str, dict[str, Any]] = {}
        self.owned_outputs: set[str] = set()

    def observe(self, entity_id: str, state: str, friendly_name: str | None = None) -> None:
        previous = self.observed.get(entity_id, {})
        self.observed[entity_id] = {
            **previous,
            "entity_id": entity_id,
            "state": state,
            "friendly_name": friendly_name or previous.get("friendly_name") or entity_id,
            "observed_at": self.now(),
        }
        command = self.commands.get(entity_id)
        if command and command.get("expected_state") == state:
            command["status"] = "confirmed"
            command["confirmed_at"] = self.now()
        elif command and command.get("expected_state") != state:
            command["status"] = "waiting_for_state"

    def status(self, entity_id: str) -> dict[str, Any]:
        observed = self.observed.get(entity_id, {"entity_id": entity_id, "state": "unknown"})
        command = self.commands.get(entity_id)
        return {
            "entity_id": entity_id,
            "friendly_name": observed.get("friendly_name") or entity_id,
            "state": observed.get("state", "unknown"),
            "observed_at": observed.get("observed_at"),
            "command": dict(command) if command else None,
            "app_owns_output": entity_id in self.owned_outputs,
        }

    async def turn_on(self, entity_id: str) -> None:
        await self._command(entity_id, "turn_on", expected_state="on")
        self.owned_outputs.add(entity_id)

    async def turn_off(self, entity_id: str) -> None:
        await self._command(entity_id, "turn_off", expected_state="off")
        self.owned_outputs.discard(entity_id)

    async def _command(self, entity_id: str, service: str, *, expected_state: str) -> None:
        domain = entity_domain(entity_id)
        if domain not in {"switch", "light"}:
            raise ValueError("saída precisa ser switch ou light")
        async with self._locks[entity_id]:
            command = {
                "action": service,
                "service": f"{domain}.{service}",
                "expected_state": expected_state,
                "sent_at": self.now(),
                "status": "sending",
            }
            self.commands[entity_id] = command
            try:
                await self.ha.call_service(domain, service, entity_id=entity_id)
            except HomeAssistantError as exc:
                command["status"] = "failed"
                command["error"] = str(exc)
                if self.event_recorder:
                    await self.event_recorder(
                        level="warning",
                        event="output_command_failed",
                        message=f"Falha ao enviar {domain}.{service} para {entity_id}: {exc}",
                        result="failed",
                    )
                raise
            command["status"] = "sent"
            if self.event_recorder:
                await self.event_recorder(
                    event="output_command_sent",
                    message=f"Comando {domain}.{service} enviado para {entity_id}; aguardando retorno do HA",
                    result="sent",
                )

    async def reconcile(self, output_entity_id: str) -> None:
        """Turn off only when every association for the output is safe to stop."""

        async with self._locks[output_entity_id]:
            now = self.now()
            for engine in self.engines():
                if (
                    not engine.config.enabled
                    or not engine.schedule_active()
                    or engine.config.output_entity_id != output_entity_id
                ):
                    continue
                if engine.input_state == "on":
                    return
                if engine.input_state == "unavailable":
                    return
                if engine.deadline_at is not None and engine.deadline_at > now:
                    return
            if output_entity_id not in self.owned_outputs:
                return
            domain = entity_domain(output_entity_id)
            try:
                await self.ha.call_service(domain, "turn_off", entity_id=output_entity_id)
            except HomeAssistantError as exc:
                command = {
                    "action": "turn_off",
                    "service": f"{domain}.turn_off",
                    "expected_state": "off",
                    "sent_at": now,
                    "status": "failed",
                    "error": str(exc),
                }
                self.commands[output_entity_id] = command
                if self.event_recorder:
                    await self.event_recorder(
                        level="warning",
                        event="output_reconcile_failed",
                        message=f"Falha ao reconciliar {output_entity_id}: {exc}",
                        result="failed",
                    )
                return
            self.commands[output_entity_id] = {
                "action": "turn_off",
                "service": f"{domain}.turn_off",
                "expected_state": "off",
                "sent_at": now,
                "status": "sent",
            }
            self.owned_outputs.discard(output_entity_id)
            if self.event_recorder:
                await self.event_recorder(
                    event="output_command_sent",
                    message=(
                        f"Comando {domain}.turn_off enviado para {output_entity_id}; aguardando retorno do HA"
                    ),
                    result="sent",
                )


class AssociationEngine:
    def __init__(
        self,
        config: Association,
        output_controller: OutputController,
        persist: Callable[[], Awaitable[None]],
        event_recorder: Callable[..., Awaitable[None]],
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        schedule_timers: bool = True,
        persisted: dict[str, Any] | None = None,
        current_minutes: Callable[[], int] | None = None,
    ):
        self.config = config
        self.output_controller = output_controller
        self.persist = persist
        self.event_recorder = event_recorder
        self.now = now
        self.sleep = sleep
        self.schedule_timers = schedule_timers
        self.persisted = persisted or {}
        self.current_minutes = current_minutes or (lambda: local_minutes(self.now()))
        self.input_state = "unavailable"
        self.phase = "unavailable"
        self.deadline_at: float | None = None
        self.last_transition_at: float | None = None
        self.last_error: str | None = None
        self._timer_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    async def initialize(self, raw_state: str | None) -> None:
        normalized = normalize_input_state(raw_state)
        schedule_active = self.schedule_active()
        should_turn_on = False
        should_reconcile = False
        async with self._lock:
            self.input_state = normalized
            self.last_transition_at = self.now()
            self._cancel_timer_locked()
            if not self.config.enabled:
                self.phase = "resting" if normalized == "off" else "unavailable"
                self.deadline_at = None
            elif normalized == "on" and schedule_active:
                self.phase = "motion"
                self.deadline_at = None
                should_turn_on = True
            elif normalized == "off" and schedule_active:
                restored_deadline = self.persisted.get("deadline_at")
                restored_state = self.persisted.get("last_input_state")
                if (
                    restored_state == "off"
                    and isinstance(restored_deadline, (int, float))
                    and restored_deadline > self.now()
                ):
                    self.deadline_at = float(restored_deadline)
                    self.phase = "waiting"
                    self.output_controller.owned_outputs.add(self.config.output_entity_id)
                    self._schedule_timer_locked()
                elif restored_state == "on" and self.config.delay_seconds:
                    # A restart creates an observation gap. Re-count from the
                    # first confirmed rest instead of assuming a missed
                    # transition happened at a known instant.
                    self.deadline_at = self.now() + self.config.delay_seconds
                    self.phase = "waiting"
                    self.output_controller.owned_outputs.add(self.config.output_entity_id)
                    self._schedule_timer_locked()
                else:
                    self.deadline_at = None
                    self.phase = "resting"
            else:
                self.deadline_at = None
                self.phase = "unavailable" if normalized == "unavailable" else "outside_schedule"
                should_reconcile = not schedule_active
        if should_turn_on:
            await self._turn_on_safely()
        if should_reconcile:
            await self.output_controller.reconcile(self.config.output_entity_id)
        await self.persist()

    async def handle_state(self, raw_state: str | None, *, source: str = "event") -> None:
        normalized = normalize_input_state(raw_state)
        schedule_active = self.schedule_active()
        should_turn_on = False
        should_reconcile = False
        async with self._lock:
            if normalized == self.input_state:
                return
            self.input_state = normalized
            self.last_transition_at = self.now()
            self.last_error = None
            self._cancel_timer_locked()
            if not self.config.enabled:
                self.phase = "resting" if normalized == "off" else "unavailable"
                self.deadline_at = None
            elif normalized == "on" and schedule_active:
                self.phase = "motion"
                self.deadline_at = None
                should_turn_on = True
            elif normalized == "off" and schedule_active:
                self.deadline_at = self.now() + self.config.delay_seconds
                self.phase = "waiting" if self.config.delay_seconds else "resting"
                self._schedule_timer_locked()
            else:
                self.phase = "unavailable" if normalized == "unavailable" else "outside_schedule"
                self.deadline_at = None
                should_reconcile = not schedule_active
        await self.event_recorder(
            event="input_transition",
            message=f"{self.config.name}: entrada {normalized} ({source})",
            result=normalized,
            association_id=self.config.id,
        )
        if not self.config.enabled:
            await self.persist()
            return
        if should_turn_on:
            await self._turn_on_safely()
        elif should_reconcile:
            await self.output_controller.reconcile(self.config.output_entity_id)
        elif normalized == "off" and self.config.delay_seconds == 0:
            await self.output_controller.reconcile(self.config.output_entity_id)
        await self.persist()

    async def process_due(self) -> None:
        async with self._lock:
            if self.deadline_at is None or self.now() < self.deadline_at:
                return
            self.deadline_at = None
            if self.input_state == "off" and self.config.enabled:
                self.phase = "resting" if self.schedule_active() else "outside_schedule"
            self._timer_task = None
        if self.config.enabled:
            await self.output_controller.reconcile(self.config.output_entity_id)
        await self.persist()

    async def reconcile_schedule(self) -> None:
        """Apply a daily window boundary even when the input state did not change."""

        if not self.config.enabled:
            return
        schedule_active = self.schedule_active()
        changed = False
        should_turn_on = False
        async with self._lock:
            if not schedule_active:
                target_phase = "unavailable" if self.input_state == "unavailable" else "outside_schedule"
                changed = self.phase != target_phase or self.deadline_at is not None
                self._cancel_timer_locked()
                self.deadline_at = None
                self.phase = target_phase
            elif self.phase == "outside_schedule":
                changed = True
                if self.input_state == "on":
                    self.phase = "motion"
                    should_turn_on = True
                elif self.input_state == "off":
                    self.phase = "resting"
                else:
                    self.phase = "unavailable"
        if not changed and schedule_active:
            return
        if should_turn_on:
            await self._turn_on_safely()
        if not schedule_active:
            await self.output_controller.reconcile(self.config.output_entity_id)
        if changed:
            await self.event_recorder(
                event="schedule_transition",
                message=(
                    f"{self.config.name}: janela diária "
                    f"{'ativa' if schedule_active else 'encerrada'}"
                ),
                result="active" if schedule_active else "inactive",
                association_id=self.config.id,
            )
            await self.persist()

    def schedule_active(self) -> bool:
        return schedule_window_active(
            self.config.schedule_enabled,
            self.config.schedule_start,
            self.config.schedule_end,
            self.current_minutes(),
        )

    async def cancel(self) -> None:
        async with self._lock:
            self._cancel_timer_locked()
            self.deadline_at = None

    async def update_config(self, config: Association) -> None:
        await self.cancel()
        self.config = config
        self.last_error = None

    def status(self) -> dict[str, Any]:
        remaining = 0
        if self.deadline_at is not None:
            remaining = max(0, math.ceil(self.deadline_at - self.now()))
        if self.phase == "motion":
            label = "Movimento"
        elif self.phase == "waiting":
            label = "Aguardando desligamento"
        elif self.phase == "resting":
            label = "Em repouso"
        elif self.phase == "outside_schedule":
            label = "Fora do horário"
        else:
            label = "Entidade indisponível"
        return {
            **self.config.model_dump(mode="json"),
            "input_state": self.input_state,
            "phase": self.phase,
            "phase_label": label,
            "remaining_seconds": remaining,
            "deadline_at": self.deadline_at,
            "last_transition_at": self.last_transition_at,
            "last_error": self.last_error,
            "output_status": self.output_controller.status(self.config.output_entity_id),
        }

    def persisted_state(self) -> dict[str, Any]:
        return {
            "last_input_state": self.input_state,
            "deadline_at": self.deadline_at,
        }

    async def _turn_on_safely(self) -> None:
        try:
            await self.output_controller.turn_on(self.config.output_entity_id)
        except HomeAssistantError as exc:
            self.last_error = str(exc)
            await self.event_recorder(
                level="warning",
                event="output_unavailable",
                message=f"{self.config.name}: saída indisponível: {exc}",
                result="unavailable",
                association_id=self.config.id,
            )

    def _schedule_timer_locked(self) -> None:
        if not self.schedule_timers or self.deadline_at is None:
            return
        self._timer_task = asyncio.create_task(
            self._wait_until_deadline(self.deadline_at),
            name=f"tecnohead-presenca-{self.config.id}",
        )

    async def _wait_until_deadline(self, deadline: float) -> None:
        try:
            while True:
                remaining = deadline - self.now()
                if remaining <= 0:
                    break
                await self.sleep(remaining)
            await self.process_due()
        except asyncio.CancelledError:
            raise

    def _cancel_timer_locked(self) -> None:
        if self._timer_task and not self._timer_task.done():
            self._timer_task.cancel()
        self._timer_task = None
