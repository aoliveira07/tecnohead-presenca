from __future__ import annotations

import pytest
from app.engine import schedule_window_active
from app.models import AssociationForm
from app.runtime import Runtime
from app.settings import Settings


def state_event(entity_id: str, state: str) -> dict:
    return {"data": {"entity_id": entity_id, "new_state": {"state": state}}}


async def build_runtime(tmp_path, fake_ha, fake_clock):
    settings = Settings(data_dir=tmp_path, supervisor_token=None, enforce_ingress=False)
    runtime = Runtime(
        settings,
        ha=fake_ha,
        now=fake_clock.now,
        schedule_timers=False,
        current_minutes=fake_clock.minutes,
    )
    await runtime.start()
    return runtime


async def add(
    runtime,
    *,
    name="Escada",
    input_id="binary_sensor.sensor_a",
    output_id="light.stair",
    delay=30,
    schedule_enabled=False,
    schedule_start="18:00",
    schedule_end="05:00",
):
    return await runtime.create_association(
        AssociationForm(
            name=name,
            input_entity_id=input_id,
            output_entity_id=output_id,
            delay_seconds=delay,
            enabled=True,
            schedule_enabled=schedule_enabled,
            schedule_start=schedule_start,
            schedule_end=schedule_end,
        )
    )


def test_schedule_window_supports_daytime_and_cross_midnight():
    assert schedule_window_active(True, "18:00", "05:00", 18 * 60)
    assert schedule_window_active(True, "18:00", "05:00", 4 * 60 + 59)
    assert not schedule_window_active(True, "18:00", "05:00", 5 * 60)
    assert not schedule_window_active(True, "18:00", "05:00", 12 * 60)
    assert schedule_window_active(True, "08:00", "10:00", 9 * 60)
    assert not schedule_window_active(True, "08:00", "10:00", 10 * 60)
    assert schedule_window_active(False, "18:00", "05:00", 12 * 60)


@pytest.mark.asyncio
async def test_single_association_turns_on_then_off_after_full_app_delay(tmp_path, fake_ha, fake_clock):
    runtime = await build_runtime(tmp_path, fake_ha, fake_clock)
    await add(runtime)

    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "on"))
    assert [(call["domain"], call["service"], call["entity_id"]) for call in fake_ha.calls] == [
        ("light", "turn_on", "light.stair")
    ]

    fake_clock.advance(30)
    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "off"))
    fake_clock.advance(30)
    await runtime.process_due()
    assert [(call["domain"], call["service"], call["entity_id"]) for call in fake_ha.calls] == [
        ("light", "turn_on", "light.stair"),
        ("light", "turn_off", "light.stair"),
    ]
    await runtime.stop()


@pytest.mark.asyncio
async def test_repeated_same_state_does_not_push_deadline(tmp_path, fake_ha, fake_clock):
    runtime = await build_runtime(tmp_path, fake_ha, fake_clock)
    await add(runtime)
    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "on"))
    fake_clock.advance(30)
    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "off"))
    fake_clock.advance(5)
    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "off"))
    fake_clock.advance(25)
    await runtime.process_due()
    assert fake_ha.calls[-1]["service"] == "turn_off"
    await runtime.stop()


@pytest.mark.asyncio
async def test_shared_output_waits_for_all_associations(tmp_path, fake_ha, fake_clock):
    runtime = await build_runtime(tmp_path, fake_ha, fake_clock)
    await add(runtime, name="A", input_id="binary_sensor.sensor_a", delay=30)
    await add(runtime, name="B", input_id="binary_sensor.sensor_b", delay=30)

    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "on"))
    fake_clock.advance(1)
    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "off"))
    fake_clock.advance(9)
    await runtime.handle_state_event(state_event("binary_sensor.sensor_b", "on"))
    fake_clock.advance(1)
    await runtime.handle_state_event(state_event("binary_sensor.sensor_b", "off"))

    fake_clock.advance(20)
    await runtime.process_due()
    assert [call["service"] for call in fake_ha.calls].count("turn_off") == 0
    fake_clock.advance(10)
    await runtime.process_due()
    assert [call["service"] for call in fake_ha.calls].count("turn_off") == 1
    await runtime.stop()


@pytest.mark.asyncio
async def test_two_outputs_are_independent_and_zero_delay_is_immediate(tmp_path, fake_ha, fake_clock):
    runtime = await build_runtime(tmp_path, fake_ha, fake_clock)
    await add(runtime, name="Escada", input_id="binary_sensor.sensor_a", output_id="light.stair", delay=0)
    await add(runtime, name="Corredor", input_id="binary_sensor.sensor_b", output_id="switch.hall", delay=45)

    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "on"))
    await runtime.handle_state_event(state_event("binary_sensor.sensor_b", "on"))
    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "off"))
    assert [(call["entity_id"], call["service"]) for call in fake_ha.calls] == [
        ("light.stair", "turn_on"),
        ("switch.hall", "turn_on"),
        ("light.stair", "turn_off"),
    ]
    await runtime.handle_state_event(state_event("binary_sensor.sensor_b", "off"))
    fake_clock.advance(45)
    await runtime.process_due()
    assert fake_ha.calls[-1]["entity_id"] == "switch.hall"
    assert fake_ha.calls[-1]["service"] == "turn_off"
    await runtime.stop()


@pytest.mark.asyncio
async def test_unavailable_never_starts_absence_timer(tmp_path, fake_ha, fake_clock):
    runtime = await build_runtime(tmp_path, fake_ha, fake_clock)
    await add(runtime)
    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "on"))
    fake_clock.advance(10)
    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "unavailable"))
    fake_clock.advance(120)
    await runtime.process_due()
    assert [call["service"] for call in fake_ha.calls].count("turn_off") == 0
    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "off"))
    fake_clock.advance(29)
    await runtime.process_due()
    assert [call["service"] for call in fake_ha.calls].count("turn_off") == 0
    fake_clock.advance(1)
    await runtime.process_due()
    assert [call["service"] for call in fake_ha.calls].count("turn_off") == 1
    await runtime.stop()


@pytest.mark.asyncio
async def test_duplicate_pair_is_rejected(tmp_path, fake_ha, fake_clock):
    runtime = await build_runtime(tmp_path, fake_ha, fake_clock)
    await add(runtime)
    with pytest.raises(ValueError, match="mesmo par"):
        await add(runtime, name="Duplicada")
    await runtime.stop()


@pytest.mark.asyncio
async def test_restart_restores_pending_deadline_without_stale_task(tmp_path, fake_ha, fake_clock):
    runtime = await build_runtime(tmp_path, fake_ha, fake_clock)
    await add(runtime)
    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "on"))
    fake_clock.advance(30)
    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "off"))
    await runtime.stop()

    restarted = await build_runtime(tmp_path, fake_ha, fake_clock)
    assert restarted.engines[next(iter(restarted.engines))].phase == "waiting"
    fake_clock.advance(30)
    await restarted.process_due()
    assert fake_ha.calls[-1]["service"] == "turn_off"
    await restarted.stop()


@pytest.mark.asyncio
async def test_schedule_blocks_activation_and_turns_off_at_daily_boundary(tmp_path, fake_ha, fake_clock):
    fake_clock.set_time(17, 0)
    runtime = await build_runtime(tmp_path, fake_ha, fake_clock)
    await add(runtime, schedule_enabled=True)

    await runtime.handle_state_event(state_event("binary_sensor.sensor_a", "on"))
    assert fake_ha.calls == []
    assert runtime.engines[next(iter(runtime.engines))].phase == "outside_schedule"

    fake_clock.set_time(18, 0)
    await runtime.process_due()
    assert [(call["service"], call["entity_id"]) for call in fake_ha.calls] == [
        ("turn_on", "light.stair")
    ]

    fake_clock.set_time(5, 0)
    await runtime.process_due()
    assert [(call["service"], call["entity_id"]) for call in fake_ha.calls] == [
        ("turn_on", "light.stair"),
        ("turn_off", "light.stair"),
    ]
    await runtime.stop()
