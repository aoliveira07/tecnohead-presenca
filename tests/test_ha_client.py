from __future__ import annotations

import pytest
from app.ha_client import HomeAssistantClient
from app.settings import Settings


@pytest.mark.asyncio
async def test_call_service_uses_authenticated_websocket_target():
    client = HomeAssistantClient(Settings(supervisor_token="test-token"))
    captured = {}

    async def fake_websocket_command(command):
        captured.update(command)
        return {"success": True}

    client.websocket_command = fake_websocket_command  # type: ignore[method-assign]
    result = await client.call_service("light", "turn_on", entity_id="light.stair")
    assert result == {"success": True}
    assert captured == {
        "type": "call_service",
        "domain": "light",
        "service": "turn_on",
        "target": {"entity_id": "light.stair"},
        "service_data": {},
    }
