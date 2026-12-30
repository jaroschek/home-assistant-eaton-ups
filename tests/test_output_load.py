"""Output load reported by modern and legacy Eaton network cards."""

from unittest.mock import MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from pysnmp.error import PySnmpError

from custom_components.eaton_ups.api import SnmpApi
from custom_components.eaton_ups.const import (
    SNMP_OID_ALARMS_PRESENT_XUPS,
    SNMP_OID_BATTERY_CAPACITY,
    SNMP_OID_OUTPUT_NUM_PHASES,
)
from custom_components.eaton_ups.coordinator import SnmpCoordinator
from custom_components.eaton_ups.sensor import SnmpOutputLoadSensorEntity

PHASE_ROOT = "1.3.6.1.4.1.534.1.4.4.1.8."
PHASE = PHASE_ROOT + "1"
TOTAL = "1.3.6.1.4.1.534.1.4.1.0"


@pytest.mark.parametrize(
    ("count", "index", "direct", "total", "expected"),
    [
        (1, 1, None, 5, 5),
        (1, 1, None, 0, 0),
        (1, 1, 14, 25, 14),
        (1, 1, 0, 25, 0),
        (1, 1, None, 125, 125),
        (1, 1, None, 200, 200),
        (1, 1, None, 201, None),
        (1, 1, None, -1, None),
        (1, 1, None, "invalid", None),
        (1, 1, None, None, None),
        (1, 2, None, 25, None),
        (0, 1, None, 25, None),
        (None, 1, None, 25, None),
        (3, 1, None, 25, None),
        (3, 2, None, 25, None),
        (3, 3, 12, 25, 12),
    ],
)
async def test_load_sources(
    coordinator: SnmpCoordinator,
    count: int | None,
    index: int,
    direct: int | None,
    total: int | str | None,
    expected: int | None,
) -> None:
    """Never duplicate the total across phases or replace a valid zero."""
    coordinator.data.update(
        {
            SNMP_OID_OUTPUT_NUM_PHASES: count,
            f"{PHASE_ROOT}{index}": direct,
            TOTAL: total,
        }
    )
    assert SnmpOutputLoadSensorEntity(coordinator, index).native_value == expected


async def test_legacy_load_recovery(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Follow changing capabilities without changing identity or caching stale load."""
    api = MagicMock(spec=SnmpApi)
    coord = SnmpCoordinator(hass, entry, api)
    coord.device_identifier = "ups"
    sensor = None
    for phases, direct, fallback, expected in [
        (1, {PHASE: 14}, None, 14),
        (1, {}, {TOTAL: 5}, 5),
        (1, {}, {TOTAL: 0}, 0),
        (1, {}, {}, None),
        (1, {}, RuntimeError("timeout"), None),
        (1, {}, PySnmpError("no response"), None),
        (1, {}, TimeoutError(), None),
        (3, {}, None, None),
        (1, {PHASE: 0}, None, 0),
    ]:
        api.reset_mock()
        responses = [
            {SNMP_OID_OUTPUT_NUM_PHASES: phases, SNMP_OID_BATTERY_CAPACITY: 95}
        ]
        if fallback is not None:
            responses.append(fallback)
        responses.append({SNMP_OID_ALARMS_PRESENT_XUPS: 0})
        if sensor is None:
            responses.append({})  # Environmental discovery
        api.get.side_effect = responses
        api.get_bulk.return_value = [direct]
        await coord.async_refresh()
        assert coord.last_update_success
        assert coord.data[SNMP_OID_BATTERY_CAPACITY] == 95
        assert coord.data[SNMP_OID_ALARMS_PRESENT_XUPS] == 0
        assert api.get.await_count == len(responses)
        if fallback is not None:
            assert api.get.await_args_list[1].args[0] == [TOTAL]
        if sensor is None:
            sensor = SnmpOutputLoadSensorEntity(coord, 1)
        else:
            with patch("homeassistant.helpers.entity.Entity.async_write_ha_state"):
                sensor._handle_coordinator_update()
        assert sensor.unique_id == f"eaton_ups_ups_{PHASE}"
        assert sensor.native_value == expected
