"""Optional XUPS ambient temperature discovery and polling."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant

from custom_components.eaton_ups import sensor
from custom_components.eaton_ups.api import SnmpApi
from custom_components.eaton_ups.const import (
    SNMP_OID_ALARMS_PRESENT_XUPS,
    SNMP_OID_AMBIENT_TEMPERATURE,
    SNMP_OID_BATTERY_CAPACITY,
)
from custom_components.eaton_ups.coordinator import SnmpCoordinator

TEMP = "1.3.6.1.4.1.534.1.6.1.0"


@pytest.mark.parametrize(
    ("reading", "expected"),
    [
        (-100, -100),
        (-1, -1),
        (0, 0),
        (55, 55),
        (200, 200),
        (-101, None),
        (201, None),
        (None, None),
        ("bad", None),
        (True, None),
        (21.5, None),
    ],
)
async def test_temperature_values(
    coordinator: SnmpCoordinator, reading: object, expected: int | None
) -> None:
    """The card reports whole degrees, including zero and subzero readings."""
    coordinator.data[TEMP] = reading
    entity = sensor.SnmpAmbientTemperatureSensorEntity(coordinator)
    assert entity.native_value == expected


@pytest.mark.parametrize("at_setup", [True, False])
async def test_temperature_discovery(
    hass: HomeAssistant, entry: ConfigEntry, at_setup: bool
) -> None:
    """Discover the first valid reading once, then retain the entity across gaps."""
    assert SNMP_OID_AMBIENT_TEMPERATURE == TEMP
    api = MagicMock(spec=SnmpApi)
    coord = entry.runtime_data = SnmpCoordinator(hass, entry, api)
    coord.device_identifier = "ups"
    added = []

    async def refresh(diagnostics: dict | Exception) -> None:
        api.get.reset_mock()
        api.get.side_effect = [{SNMP_OID_BATTERY_CAPACITY: 93}, diagnostics, {}]
        await coord.async_refresh()
        assert coord.last_update_success
        assert coord.data[SNMP_OID_BATTERY_CAPACITY] == 93
        base, optional = api.get.await_args_list[:2]
        assert TEMP not in base.args[0]
        assert {TEMP, SNMP_OID_ALARMS_PRESENT_XUPS} <= set(optional.args[0])
        assert optional.kwargs["timeout"] == 5

    await refresh({TEMP: 55} if at_setup else {SNMP_OID_ALARMS_PRESENT_XUPS: 0})
    await sensor.async_setup_entry(hass, entry, added.extend)
    if not at_setup:
        assert coord.data[SNMP_OID_ALARMS_PRESENT_XUPS] == 0
        await refresh({TEMP: 201})
        await refresh(TimeoutError())
        assert not any(e.device_class == SensorDeviceClass.TEMPERATURE for e in added)
        await refresh({TEMP: 0})

    [entity] = [e for e in added if e.device_class == SensorDeviceClass.TEMPERATURE]
    assert entity.native_value == (55 if at_setup else 0)
    assert entity.native_unit_of_measurement == UnitOfTemperature.CELSIUS
    assert entity.state_class == SensorStateClass.MEASUREMENT
    assert entity.has_entity_name
    assert entity.translation_key == "ambient_temperature"
    assert entity.unique_id == f"eaton_ups_ups_{TEMP}"

    entry.async_on_unload(coord.async_add_listener(entity._handle_coordinator_update))
    with patch("homeassistant.helpers.entity.Entity.async_write_ha_state"):
        for diagnostics, expected in [
            ({}, None),
            ({TEMP: -4}, -4),
            (TimeoutError(), None),
            ({TEMP: 25}, 25),
        ]:
            await refresh(diagnostics)
            assert entity.native_value == expected
    assert [e for e in added if e.device_class == SensorDeviceClass.TEMPERATURE] == [
        entity
    ]
    await entry._async_process_on_unload(hass)


async def test_temperature_unsupported(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Do not add an empty entity or continue discovery after unloading."""
    coord = entry.runtime_data = SnmpCoordinator(hass, entry, MagicMock(spec=SnmpApi))
    coord.device_identifier = "ups"
    coord.async_set_updated_data({})
    added = []
    await sensor.async_setup_entry(hass, entry, added.extend)
    await entry._async_process_on_unload(hass)
    coord.async_set_updated_data({TEMP: 55})
    assert not any(e.device_class == SensorDeviceClass.TEMPERATURE for e in added)


def test_temperature_translations() -> None:
    """Name the measurement independently of the input phases."""
    root = Path(sensor.__file__).parent
    for path, name in [
        ("strings.json", "Ambient temperature"),
        ("translations/en.json", "Ambient temperature"),
        ("translations/de.json", "Umgebungstemperatur"),
    ]:
        data = json.loads((root / path).read_text(encoding="utf-8"))
        assert data["entity"]["sensor"]["ambient_temperature"]["name"] == name
