from __future__ import annotations

from app.main import create_app
from app.runtime import Runtime
from app.settings import Settings
from fastapi.testclient import TestClient

from tests.conftest import FakeHomeAssistant


def test_api_lists_entities_and_rejects_duplicate_pair(tmp_path):
    settings = Settings(data_dir=tmp_path, supervisor_token=None, enforce_ingress=False)
    runtime = Runtime(settings, ha=FakeHomeAssistant(), schedule_timers=False)
    app = create_app(settings, runtime)
    with TestClient(app) as client:
        entities = client.get("/api/entities")
        assert entities.status_code == 200
        assert any(item["entity_id"] == "binary_sensor.digital_input" for item in entities.json()["inputs"])
        payload = {
            "name": "Escada",
            "input_entity_id": "binary_sensor.sensor_a",
            "output_entity_id": "light.stair",
            "delay_seconds": 30,
            "enabled": True,
            "schedule_enabled": True,
            "schedule_start": "18:00",
            "schedule_end": "05:00",
        }
        created = client.post("/api/associations", json=payload)
        assert created.status_code == 200
        assert created.json()["schedule_enabled"] is True
        assert created.json()["schedule_start"] == "18:00"
        assert created.json()["schedule_end"] == "05:00"
        duplicate = client.post("/api/associations", json={**payload, "name": "Duplicada"})
        assert duplicate.status_code == 400
