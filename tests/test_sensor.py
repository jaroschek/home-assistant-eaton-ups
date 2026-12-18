"""Tests for missing UPS measurements and independent sensor options."""

from enum import Enum
from unittest.mock import patch

import pytest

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


@pytest.mark.parametrize(
    ("sensor_type", "options_enum"),
    [
        (SnmpBatteryAbmStatusSensorEntity, const.AbmStatus),
        (SnmpBatteryTestStatusSensorEntity, const.BatteryTestStatus),
        (SnmpInputSourceSensorEntity, const.InputSource),
        (SnmpInputStatusSensorEntity, const.InputStatus),
        (SnmpOutputSourceSensorEntity, const.OutputSource),
        (SnmpOutputStatusSensorEntity, const.OutputStatus),
    ],
)
async def test_independent_options(
    coordinator: SnmpCoordinator,
    sensor_type: type[SnmpSensorEntity],
    options_enum: type[Enum],
) -> None:
    """Changing one entity's options must not affect another instance."""
    first = sensor_type(coordinator)
    second = sensor_type(coordinator)
    expected = [member.value for member in options_enum]
    assert first.options == second.options == expected
    assert first.options is not second.options
    first.options.clear()
    assert second.options == expected
