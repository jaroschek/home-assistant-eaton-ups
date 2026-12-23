"""Tests for UPS measurements and the public state codes used in automations."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.components.homeassistant.triggers import state
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import ATTR_BATTERY_LEVEL
from homeassistant.core import HomeAssistant

from custom_components.eaton_ups import const
from custom_components.eaton_ups.coordinator import SnmpCoordinator
from custom_components.eaton_ups.sensor import (
    SnmpBatteryAbmStatusSensorEntity,
    SnmpBatteryTestStatusSensorEntity,
    SnmpInputSourceSensorEntity,
    SnmpInputStatusSensorEntity,
    SnmpOutputCumulativeEnergySensorEntity,
    SnmpOutputSourceSensorEntity,
    SnmpOutputStatusSensorEntity,
    SnmpSensorEntity,
)

READING = const.SNMP_OID_OUTPUT_CUMULATIVE_ENERGY


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        pytest.param({}, None, id="missing"),
        pytest.param({READING: None}, None, id="none"),
        pytest.param({READING: ""}, None, id="empty"),
        pytest.param({READING: 0}, 0, id="zero"),
        pytest.param({READING: 1234}, 1234, id="measurement"),
    ],
)
async def test_sensor_readings(
    coordinator: SnmpCoordinator,
    data: dict[str, int | str | None],
    expected: float | None,
) -> None:
    """Unknown measurements must not become zeros or cause arithmetic errors."""
    coordinator.data.update(data)
    sensor = SnmpOutputCumulativeEnergySensorEntity(coordinator)
    assert sensor.native_value == expected
    assert "snmp_value" not in sensor.extra_state_attributes


async def test_sensor_update_missing(coordinator: SnmpCoordinator) -> None:
    """An existing sensor must become unknown when its reading disappears."""
    coordinator.data[READING] = 1234
    sensor = SnmpOutputCumulativeEnergySensorEntity(coordinator)
    coordinator.data.pop(READING)
    with patch(
        "homeassistant.helpers.entity.Entity.async_write_ha_state"
    ) as write_state:
        sensor._handle_coordinator_update()
        write_state.assert_called_once()
    assert sensor.native_value is None


# Pin the state names independently of the Python enums. Codes are consecutive
# within each sensor, starting at zero for input and output status only.
ENUM_SENSORS = [
    (
        SnmpBatteryAbmStatusSensorEntity,
        const.SNMP_OID_BATTERY_ABM_STATUS,
        "abm_status",
        1,
        (
            "charging discharging floating resting device_unknown disconnected "
            "under_test check_battery"
        ),
    ),
    (
        SnmpBatteryTestStatusSensorEntity,
        const.SNMP_OID_BATTERY_TEST_STATUS,
        "battery_test_status",
        1,
        "device_unknown passed failed in_progress not_supported inhibited scheduled",
    ),
    (
        SnmpInputSourceSensorEntity,
        const.SNMP_OID_INPUT_SOURCE,
        "input_source",
        1,
        (
            "other no_source primary_utility bypass_feed secondary_utility generator "
            "flywheel fuel_cell"
        ),
    ),
    (
        SnmpInputStatusSensorEntity,
        const.SNMP_OID_INPUT_STATUS,
        "input_status",
        0,
        "device_unknown bad good",
    ),
    (
        SnmpOutputSourceSensorEntity,
        const.SNMP_OID_OUTPUT_SOURCE,
        "output_source",
        1,
        (
            "other no_source normal bypass battery booster reducer parallel_capacity "
            "parallel_redundant high_efficiency_mode maintenance_bypass ess_mode"
        ),
    ),
    (
        SnmpOutputStatusSensorEntity,
        const.SNMP_OID_OUTPUT_STATUS,
        "output_status",
        0,
        "device_unknown not_powered not_protected protected powered_no_continuity",
    ),
]


@pytest.mark.parametrize("sensor_type", [case[0] for case in ENUM_SENSORS])
async def test_independent_options(
    coordinator: SnmpCoordinator,
    sensor_type: type[SnmpSensorEntity],
) -> None:
    """Changing one entity's options must not affect another instance."""
    first = sensor_type(coordinator)
    second = sensor_type(coordinator)
    assert first.options is not None
    assert first.options is not second.options
    expected = first.options.copy()
    first.options.clear()
    assert second.options == expected


@pytest.mark.parametrize(("sensor_type", "oid", "key", "start", "states"), ENUM_SENSORS)
async def test_enum_states(
    coordinator: SnmpCoordinator,
    sensor_type: type[SnmpSensorEntity],
    oid: str,
    key: str,
    start: int,
    states: str,
) -> None:
    """Keep the original entity identity and publish matching states and raw codes."""
    coordinator.data.update({oid: start, const.SNMP_OID_BATTERY_CAPACITY: 97})
    sensor = sensor_type(coordinator)
    options = states.split()
    assert sensor.device_class == SensorDeviceClass.ENUM
    assert sensor.translation_key == key
    assert sensor.unique_id == f"eaton_ups_serial_{oid}"
    assert sensor.capability_attributes["options"] == options
    assert sensor.native_value == options[0]
    assert sensor.extra_state_attributes["snmp_value"] == start

    with patch("homeassistant.helpers.entity.Entity.async_write_ha_state"):
        for code, expected in enumerate(options, start):
            coordinator.data[oid] = code
            sensor._handle_coordinator_update()
            assert sensor.native_value == expected
            assert sensor.extra_state_attributes == {
                ATTR_BATTERY_LEVEL: 97,
                "snmp_value": code,
            }
            assert coordinator.data[oid] == code


async def test_enum_unknown_and_recovery(coordinator: SnmpCoordinator) -> None:
    """Distinguish a reported unknown from missing or unsupported SNMP values."""
    oid = const.SNMP_OID_OUTPUT_STATUS
    sensor = SnmpOutputStatusSensorEntity(coordinator)
    assert sensor.native_value is None
    assert sensor.extra_state_attributes["snmp_value"] is None
    with patch("homeassistant.helpers.entity.Entity.async_write_ha_state"):
        for value, expected, raw in [
            (0, "device_unknown", 0),
            (999, None, 999),
            (None, None, None),
            ("", None, None),
            ("invalid", None, None),
            (True, None, None),
            (1.5, None, None),
            (3, "protected", 3),
        ]:
            coordinator.data[oid] = value
            sensor._handle_coordinator_update()
            assert sensor.native_value == expected
            assert sensor.extra_state_attributes["snmp_value"] == raw


@pytest.mark.usefixtures("registries")
async def test_battery_test_state_trigger(
    hass: HomeAssistant, coordinator: SnmpCoordinator
) -> None:
    """The visual editor passes its selected option to HA as a list (#91)."""
    sensor = SnmpBatteryTestStatusSensorEntity(coordinator)
    selected = sensor.capability_attributes["options"][2]
    trigger = await state.async_validate_trigger_config(
        hass,
        {
            "platform": "state",
            "entity_id": ["sensor.ups_battery_test_status"],
            "from": None,
            "to": [selected],
        },
    )
    assert trigger["to"] == ["failed"]


def test_enum_translations() -> None:
    """Every state and its SNMP attribute must have a label in both languages."""
    root = Path(const.__file__).parent
    english, german, strings = (
        json.loads((root / filename).read_text(encoding="utf-8"))["entity"]["sensor"]
        for filename in ("translations/en.json", "translations/de.json", "strings.json")
    )
    for _, _, key, _, states in ENUM_SENSORS:
        assert english[key] == strings[key]
        for labels in (english[key], german[key]):
            assert set(labels["state"]) == set(states.split())
            assert all(labels["state"].values())
            assert labels["state_attributes"]["snmp_value"]["name"]
    assert english["battery_test_status"]["state"]["failed"] == "Failed"
    assert german["battery_test_status"]["state"]["failed"] == "Fehlgeschlagen"
