"""Utility frequency polling and Home Assistant sensor behavior."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfFrequency
from homeassistant.core import HomeAssistant
from pysnmp.proto.rfc1902 import Integer, ObjectName
from pysnmp.proto.rfc1905 import NoSuchObject

from custom_components.eaton_ups import api as api_module
from custom_components.eaton_ups import sensor
from custom_components.eaton_ups.api import SnmpApi
from custom_components.eaton_ups.const import (
    SNMP_OID_BATTERY_CAPACITY,
    SNMP_OID_INPUT_FREQUENCY,
    SNMP_OID_INPUT_FREQUENCY_RFC1628,
    SNMP_OID_INPUT_NUM_PHASES,
)
from custom_components.eaton_ups.coordinator import SnmpCoordinator


@pytest.mark.parametrize(
    ("eaton", "standard", "expected"),
    [
        (500, 600, 50.0),
        (499, None, 49.9),
        (0, 500, 0.0),
        (None, 600, 60.0),
        ("", 501, 50.1),
        (-1, 500, 50.0),
        ("invalid", None, None),
        (None, None, None),
    ],
)
async def test_frequency(
    coordinator: SnmpCoordinator, eaton, standard, expected: float | None
) -> None:
    """Prefer Eaton's scalar, including a real zero, and retain tenths of Hz."""
    coordinator.data.update(
        {
            SNMP_OID_INPUT_FREQUENCY: eaton,
            SNMP_OID_INPUT_FREQUENCY_RFC1628: standard,
        }
    )
    entity = sensor.SnmpInputFrequencySensorEntity(coordinator)
    assert entity.native_value == expected
    assert entity.device_class == SensorDeviceClass.FREQUENCY
    assert entity.native_unit_of_measurement == UnitOfFrequency.HERTZ
    assert entity.state_class == SensorStateClass.MEASUREMENT
    assert entity.name == "UPS Utility Frequency"


@pytest.mark.parametrize("phases", [0, 1, 3])
async def test_one_frequency_sensor(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: SnmpCoordinator, phases: int
) -> None:
    """Create one stable entity even when the phase count is missing."""
    entry.runtime_data = coordinator
    coordinator.data[SNMP_OID_INPUT_NUM_PHASES] = phases
    added = []
    await sensor.async_setup_entry(hass, entry, added.extend)
    [frequency] = [e for e in added if e.device_class == SensorDeviceClass.FREQUENCY]
    assert frequency.native_value is None
    original = frequency.unique_id
    with patch("homeassistant.helpers.entity.Entity.async_write_ha_state"):
        for data, expected in [
            ({SNMP_OID_INPUT_FREQUENCY_RFC1628: 500}, 50.0),
            ({SNMP_OID_INPUT_FREQUENCY: 501}, 50.1),
            ({}, None),
        ]:
            coordinator.data = data
            frequency._handle_coordinator_update()
            assert frequency.native_value == expected
            assert frequency.unique_id == original


@pytest.mark.parametrize("version", ["1", "3"])
async def test_partial_views(
    hass: HomeAssistant, entry: ConfigEntry, version: str
) -> None:
    """Exercise missing frequency OIDs and recovery with both SNMP versions."""
    api = SnmpApi(MagicMock())
    api._version = version
    api._credentials = MagicMock()
    api._target = MagicMock()
    coordinator = SnmpCoordinator(hass, entry, api)
    coordinator.device_identifier = "ups"
    primary = "1.3.6.1.4.1.534.1.3.1.0"
    secondary = "1.3.6.1.2.1.33.1.3.3.1.2.1"
    assert {primary, secondary} <= set(coordinator._base_oids)
    for available, expected in [
        ({secondary: 500}, 50.0),
        ({}, None),
        ({primary: 599, secondary: 500}, 59.9),
    ]:
        keys = list(coordinator._base_oids)
        replies = []
        row = [(ObjectName(SNMP_OID_BATTERY_CAPACITY), Integer(93))]
        for key in (primary, secondary):
            if key in available:
                row.append((ObjectName(key), Integer(available[key])))
            elif version == "1":
                replies.append((None, 2, keys.index(key) + 1, []))
                keys.remove(key)
            else:
                row.append((ObjectName(key), NoSuchObject()))
        replies.append((None, 0, 0, row))
        replies.append((None, 0, 0, []))  # Optional alarm scalars
        replies.append((None, 0, 0, []))  # Environmental discovery
        with (
            patch.object(api_module.hlapi, "get_cmd", AsyncMock(side_effect=replies)),
            # Exercise the original v1 retry path on an agent with no successor.
            patch.object(
                api_module.hlapi, "next_cmd", AsyncMock(return_value=(None, 2, 1, []))
            ),
        ):
            await coordinator.async_refresh()
        assert coordinator.last_update_success
        assert coordinator.data[SNMP_OID_BATTERY_CAPACITY] == 93
        assert (
            sensor.SnmpInputFrequencySensorEntity(coordinator).native_value == expected
        )
