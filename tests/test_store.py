from __future__ import annotations

import json

import pytest
from app.models import Association, PersistedRuntimeState
from app.store import ConfigStore


@pytest.mark.asyncio
async def test_store_round_trip_is_atomic_and_persistent(tmp_path):
    store = ConfigStore(tmp_path)
    association = Association(
        name="Escada",
        input_entity_id="binary_sensor.sensor_a",
        output_entity_id="light.stair",
        delay_seconds=30,
    )
    runtime = {association.id: PersistedRuntimeState(last_input_state="off", deadline_at=1234.0)}
    await store.save([association], runtime)
    loaded = await ConfigStore(tmp_path).load()
    assert loaded.associations[0].name == "Escada"
    assert loaded.runtime[association.id].deadline_at == 1234.0
    assert (tmp_path / "config.json").exists()


@pytest.mark.asyncio
async def test_store_migrates_old_associations_to_all_day_schedule(tmp_path):
    (tmp_path / "config.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "associations": [
                    {
                        "id": "legacy",
                        "name": "Escada",
                        "input_entity_id": "binary_sensor.sensor_a",
                        "output_entity_id": "light.stair",
                        "delay_seconds": 30,
                        "enabled": True,
                    }
                ],
                "runtime": {},
            }
        ),
        encoding="utf-8",
    )

    loaded = await ConfigStore(tmp_path).load()

    assert loaded.schema_version == 2
    assert loaded.associations[0].schedule_enabled is False
    assert loaded.associations[0].schedule_start == "18:00"
    assert loaded.associations[0].schedule_end == "05:00"
