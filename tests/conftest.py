from __future__ import annotations

import copy

import pytest


class FakeClock:
    def __init__(self, value: float = 1_000.0):
        self.value = value
        self.minute_of_day = 12 * 60

    def now(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds
        self.minute_of_day = (self.minute_of_day + seconds / 60) % (24 * 60)

    def minutes(self) -> int:
        return int(self.minute_of_day)

    def set_time(self, hour: int, minute: int = 0) -> None:
        self.minute_of_day = hour * 60 + minute


class FakeHomeAssistant:
    def __init__(self):
        self.calls: list[dict] = []
        self.catalog = [
            {
                "entity_id": "binary_sensor.sensor_a",
                "domain": "binary_sensor",
                "friendly_name": "Sensor A",
                "state": "off",
            },
            {
                "entity_id": "binary_sensor.sensor_b",
                "domain": "binary_sensor",
                "friendly_name": "Sensor B",
                "state": "off",
            },
            {
                "entity_id": "binary_sensor.digital_input",
                "domain": "binary_sensor",
                "friendly_name": "Entrada digital",
                "state": "off",
                "device_class": None,
            },
            {"entity_id": "light.stair", "domain": "light", "friendly_name": "Luz da escada", "state": "off"},
            {
                "entity_id": "switch.hall",
                "domain": "switch",
                "friendly_name": "Relé do corredor",
                "state": "off",
            },
            {"entity_id": "light.other", "domain": "light", "friendly_name": "Outra luz", "state": "off"},
        ]

    async def start(self):
        return None

    async def stop(self):
        return None

    async def get_entity_catalog(self):
        return copy.deepcopy(self.catalog)

    async def call_service(self, domain, service, *, entity_id, data=None):
        self.calls.append(
            {"domain": domain, "service": service, "entity_id": entity_id, "data": copy.deepcopy(data or {})}
        )
        for item in self.catalog:
            if item["entity_id"] == entity_id and service in {"turn_on", "turn_off"}:
                item["state"] = "on" if service == "turn_on" else "off"
        return {"success": True}


@pytest.fixture
def fake_clock():
    return FakeClock()


@pytest.fixture
def fake_ha():
    return FakeHomeAssistant()
