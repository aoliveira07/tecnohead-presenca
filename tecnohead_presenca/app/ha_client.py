from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp

from app.settings import Settings

LOGGER = logging.getLogger("tecnohead.presenca.ha")


class HomeAssistantError(RuntimeError):
    pass


class HomeAssistantUnavailable(HomeAssistantError):
    pass


class HomeAssistantServiceError(HomeAssistantError):
    pass


class HomeAssistantClient:
    """Home Assistant Core client through the Supervisor proxy."""

    def __init__(self, settings: Settings, session: aiohttp.ClientSession | None = None):
        self.settings = settings
        self._session = session
        self._owns_session = session is None

    async def start(self) -> None:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.settings.ha_request_timeout)
            )

    async def stop(self) -> None:
        if self._session is not None and self._owns_session:
            await self._session.close()
        if self._owns_session:
            self._session = None

    def _headers(self) -> dict[str, str]:
        if not self.settings.supervisor_token:
            raise HomeAssistantUnavailable("SUPERVISOR_TOKEN não está disponível no App")
        return {
            "Authorization": f"Bearer {self.settings.supervisor_token}",
            "Content-Type": "application/json",
        }

    async def _request(self, method: str, url: str, **kwargs: Any) -> Any:
        if self._session is None:
            await self.start()
        assert self._session is not None
        try:
            async with self._session.request(method, url, headers=self._headers(), **kwargs) as response:
                raw = await response.text()
        except (TimeoutError, aiohttp.ClientError) as exc:
            raise HomeAssistantUnavailable("Home Assistant indisponível") from exc
        try:
            payload = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            payload = raw
        if response.status >= 400:
            detail = payload.get("message", payload) if isinstance(payload, dict) else payload
            raise HomeAssistantServiceError(f"Home Assistant respondeu HTTP {response.status}: {detail}")
        return payload

    async def get_states(self) -> list[dict[str, Any]]:
        payload = await self._request("GET", f"{self.settings.core_api_url}/states")
        return payload if isinstance(payload, list) else []

    async def get_entity_catalog(self) -> list[dict[str, Any]]:
        states = await self.get_states()
        registry: list[dict[str, Any]] = []
        try:
            result = await self.websocket_command({"type": "config/entity_registry/list"})
            if isinstance(result, list):
                registry = result
        except HomeAssistantError:
            LOGGER.warning("registro de entidades indisponível; usando friendly_name do estado")
        registry_by_id = {
            item.get("entity_id"): item
            for item in registry
            if isinstance(item, dict) and item.get("entity_id")
        }
        catalog: list[dict[str, Any]] = []
        for state in states:
            entity_id = state.get("entity_id")
            if not isinstance(entity_id, str) or "." not in entity_id:
                continue
            domain = entity_id.split(".", 1)[0]
            if domain != "binary_sensor" and domain not in {"switch", "light"}:
                continue
            attrs = state.get("attributes") if isinstance(state.get("attributes"), dict) else {}
            entry = registry_by_id.get(entity_id, {})
            friendly_name = (
                attrs.get("friendly_name") or entry.get("name") or entry.get("original_name") or entity_id
            )
            catalog.append(
                {
                    "entity_id": entity_id,
                    "domain": domain,
                    "friendly_name": str(friendly_name),
                    "state": str(state.get("state", "unknown")),
                    "device_class": attrs.get("device_class"),
                    "last_changed": state.get("last_changed"),
                }
            )
        catalog.sort(key=lambda item: (item["domain"], item["friendly_name"].casefold(), item["entity_id"]))
        return catalog

    async def get_state(self, entity_id: str) -> dict[str, Any] | None:
        try:
            payload = await self._request("GET", f"{self.settings.core_api_url}/states/{entity_id}")
        except HomeAssistantServiceError as exc:
            if "HTTP 404" in str(exc):
                return None
            raise
        return payload if isinstance(payload, dict) else None

    async def call_service(
        self,
        domain: str,
        service: str,
        *,
        entity_id: str,
        data: dict[str, Any] | None = None,
    ) -> Any:
        return await self.websocket_command(
            {
                "type": "call_service",
                "domain": domain,
                "service": service,
                "target": {"entity_id": entity_id},
                "service_data": dict(data or {}),
            }
        )

    async def websocket_command(self, command: dict[str, Any]) -> Any:
        if not self.settings.supervisor_token:
            raise HomeAssistantUnavailable("SUPERVISOR_TOKEN não está disponível no App")
        if self._session is None:
            await self.start()
        assert self._session is not None
        try:
            async with self._session.ws_connect(
                self.settings.core_ws_url,
                timeout=self.settings.ha_request_timeout,
                heartbeat=30,
            ) as ws:
                await self._authenticate(ws)
                message_id = 1
                await ws.send_json({"id": message_id, **command})
                while True:
                    message = await asyncio.wait_for(ws.receive(), timeout=self.settings.ha_request_timeout)
                    if message.type != aiohttp.WSMsgType.TEXT:
                        raise HomeAssistantUnavailable(
                            "Home Assistant encerrou o WebSocket durante o comando"
                        )
                    payload = json.loads(message.data)
                    if payload.get("id") != message_id:
                        continue
                    if not payload.get("success", False):
                        raise HomeAssistantServiceError(str(payload.get("error", "comando rejeitado")))
                    return payload.get("result")
        except HomeAssistantError:
            raise
        except (TimeoutError, aiohttp.ClientError, json.JSONDecodeError) as exc:
            raise HomeAssistantUnavailable("WebSocket do Home Assistant indisponível") from exc

    async def state_event_stream(
        self,
        callback: Callable[[dict[str, Any]], Awaitable[None]],
        stop_event: asyncio.Event,
    ) -> None:
        delay = 1.0
        while not stop_event.is_set():
            try:
                await self._state_event_connection(callback, stop_event)
                delay = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                LOGGER.warning("stream de eventos HA indisponível: %s", exc)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=delay)
                except TimeoutError:
                    pass
                delay = min(delay * 2, 60.0)

    async def _state_event_connection(
        self,
        callback: Callable[[dict[str, Any]], Awaitable[None]],
        stop_event: asyncio.Event,
    ) -> None:
        if self._session is None:
            await self.start()
        assert self._session is not None
        async with self._session.ws_connect(
            self.settings.core_ws_url,
            timeout=self.settings.ha_request_timeout,
            heartbeat=30,
        ) as ws:
            await self._authenticate(ws)
            message_id = 1
            await ws.send_json({"id": message_id, "type": "subscribe_events", "event_type": "state_changed"})
            subscribed = await asyncio.wait_for(ws.receive(), timeout=self.settings.ha_request_timeout)
            if subscribed.type != aiohttp.WSMsgType.TEXT:
                raise HomeAssistantUnavailable("assinatura de eventos encerrada pelo Home Assistant")
            result = json.loads(subscribed.data)
            if not result.get("success", False):
                raise HomeAssistantServiceError("assinatura de eventos rejeitada")
            while not stop_event.is_set():
                try:
                    message = await asyncio.wait_for(ws.receive(), timeout=1.0)
                except TimeoutError:
                    continue
                if message.type != aiohttp.WSMsgType.TEXT:
                    raise HomeAssistantUnavailable("stream de eventos encerrado pelo Home Assistant")
                payload = json.loads(message.data)
                if payload.get("type") == "event" and isinstance(payload.get("event"), dict):
                    await callback(payload["event"])

    async def _authenticate(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        greeting = await asyncio.wait_for(ws.receive(), timeout=self.settings.ha_request_timeout)
        if greeting.type != aiohttp.WSMsgType.TEXT:
            raise HomeAssistantUnavailable("saudação WebSocket inesperada")
        greeting_payload = json.loads(greeting.data)
        if greeting_payload.get("type") != "auth_required":
            raise HomeAssistantUnavailable("Home Assistant não pediu autenticação WebSocket")
        await ws.send_json({"type": "auth", "access_token": self.settings.supervisor_token})
        auth = await asyncio.wait_for(ws.receive(), timeout=self.settings.ha_request_timeout)
        if auth.type != aiohttp.WSMsgType.TEXT:
            raise HomeAssistantUnavailable("resposta de autenticação WebSocket inválida")
        auth_payload = json.loads(auth.data)
        if auth_payload.get("type") != "auth_ok":
            detail = auth_payload.get("message") or auth_payload.get("code") or "falha desconhecida"
            raise HomeAssistantUnavailable(f"autenticação WebSocket falhou ({detail})")
