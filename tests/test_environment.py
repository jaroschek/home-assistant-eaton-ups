"""Regression coverage for optional XUPS, EMP and indexed environmental readings."""

import asyncio
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from pysnmp.error import PySnmpError

from custom_components.eaton_ups import binary_sensor, sensor
from custom_components.eaton_ups.alarms import decode_alarms
from custom_components.eaton_ups.api import SnmpApi
from custom_components.eaton_ups.const import (
    SNMP_OID_ALARMS_PRESENT,
    SNMP_OID_AMBIENT_TEMPERATURE,
    SNMP_OID_BATTERY_CAPACITY,
)
from custom_components.eaton_ups.coordinator import SnmpCoordinator
from custom_components.eaton_ups.environment import EnvironmentReader

# Explicit paths keep the expected table layout independent of the implementation.
XUPS = "1.3.6.1.4.1.534.1.6"
EMP = "1.3.6.1.4.1.534.6.8.1"
COUNT = f"{EMP}.1.1.0"
UNIT = f"{EMP}.2.5.0"
TEMP = f"{EMP}.2.3.1.3.1.1"
HUMIDITY = f"{EMP}.3.3.1.3.1.1"
DIGITAL = f"{EMP}.4.3.1.3.1.1"
CONTACT = f"{XUPS}.8.1.3.1"
LAYOUT = {
    COUNT: 1,
    UNIT: 1,
    f"{EMP}.1.4.1.1.1": 2,
    f"{EMP}.1.4.1.3.1": 1,
    f"{EMP}.1.4.1.4.1": 1,
    f"{EMP}.1.4.1.5.1": 1,
    f"{EMP}.2.3.1.4.1.1": 2,
    f"{EMP}.3.3.1.4.1.1": 2,
    f"{EMP}.4.3.1.5.1.1": 2,
}
VALUES = {TEMP: 211, HUMIDITY: 478, DIGITAL: 0}


def api_for(data: dict) -> MagicMock:
    """Return only the requested readings and allow updates between polls."""
    api = MagicMock(spec=SnmpApi)

    def get(oids, *, timeout=None, discover=False):
        return {oid: data[oid] for oid in oids if oid in data}

    api.get.side_effect = get
    return api


@pytest.mark.parametrize(
    ("unit", "raw", "expected"),
    [
        (1, 0, 0),
        (1, -27, -2.7),
        (1, 213, 21.3),
        (2, 680, 20),
        (2, -400, -40),
        (0, 2932, 20.05),
        (None, 210, None),
        (3, 210, None),
        (True, 210, None),
        (1, True, None),
        (1, 65535, None),
        (1, "bad", None),
    ],
)
async def test_indexed_temperature(
    unit: object, raw: object, expected: float | None
) -> None:
    """Use the declared TemperatureUnitType and never guess a missing unit."""
    data = {**LAYOUT, **VALUES, UNIT: unit, TEMP: raw}
    readings = await EnvironmentReader(api_for(data)).read()
    assert readings[HUMIDITY].value == 47.8
    if expected is None:
        assert TEMP not in readings
    else:
        assert readings[TEMP].value == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (0, 0),
        (1000, 100),
        (666, 66.6),
        (-1, None),
        (1001, None),
        (True, None),
    ],
)
async def test_relative_humidity(raw: object, expected: float | None) -> None:
    """Keep valid zero readings and reject invalid relative humidity."""
    data = {**LAYOUT, **VALUES, HUMIDITY: raw}
    readings = await EnvironmentReader(api_for(data)).read()
    if expected is None:
        assert HUMIDITY not in readings
    else:
        assert readings[HUMIDITY].value == expected


@pytest.mark.parametrize(
    ("state", "expected"),
    [(1, True), (2, False), (3, True), (4, False), (0, None), (5, None)],
)
async def test_legacy_emp(state: int, expected: bool | None) -> None:
    """Use whole degrees and percent, and distinguish open and closed contacts."""
    data = {
        f"{XUPS}.4.0": 0,
        f"{XUPS}.5.0": -7,
        f"{XUPS}.6.0": 52,
        f"{XUPS}.7.0": 2,
        CONTACT: state,
        f"{XUPS}.8.1.3.2": 2,
    }
    readings = await EnvironmentReader(api_for(data)).read()
    assert readings[f"{XUPS}.4.0"].value == 0
    assert readings[f"{XUPS}.5.0"].value == -7
    assert readings[f"{XUPS}.6.0"].value == 52
    assert readings[f"{XUPS}.8.1.3.2"].value is False
    if expected is None:
        assert CONTACT not in readings
    else:
        assert readings[CONTACT].value is expected


@pytest.mark.parametrize("count", [-1, 4, 10**9, "2", True, 1.5])
async def test_bounded_discovery(count: object) -> None:
    """An invalid device count never triggers a walk."""
    api = api_for({COUNT: count})
    assert not await EnvironmentReader(api).read()
    api.get.assert_awaited_once()


async def test_distinct_channels_and_status() -> None:
    """Keep indices separate, reject stale values and avoid duplicate legacy aliases."""
    second = f"{EMP}.2.3.1.3.1.2"
    third = f"{EMP}.3.3.1.3.3.1"
    data = {
        **LAYOUT,
        **VALUES,
        COUNT: 3,
        f"{XUPS}.5.0": 21,
        f"{XUPS}.6.0": 48,
        f"{EMP}.1.4.1.3.1": 2,
        second: -33,
        f"{EMP}.2.3.1.4.1.2": 2,
        f"{EMP}.1.4.1.1.2": 3,
        f"{EMP}.1.4.1.3.2": 1,
        f"{EMP}.2.3.1.3.2.1": 180,
        f"{EMP}.2.3.1.4.2.1": 2,
        f"{EMP}.1.4.1.1.3": 2,
        f"{EMP}.1.4.1.4.3": 1,
        f"{EMP}.1.4.1.3.3": 999,
        third: 590,
        f"{EMP}.3.3.1.4.3.1": 2,
    }
    api = api_for(data)
    reader = EnvironmentReader(api)
    readings = await reader.read()
    assert set(readings) == {TEMP, HUMIDITY, DIGITAL, second, third}
    assert readings[second].index == "1.2" and readings[second].value == -3.3
    assert readings[third].index == "3.1" and readings[third].value == 59
    assert readings[DIGITAL].value is False
    assert api.get.await_count == 4
    data[f"{EMP}.2.2.1.2.1.2"] = 0
    data[f"{EMP}.3.3.1.4.3.1"] = 3
    data[f"{EMP}.4.3.1.5.1.1"] = 0
    assert set(await reader.read()) == {TEMP, HUMIDITY}
    data[f"{EMP}.1.4.1.1.1"] = 3
    assert not await reader.read()


async def test_environment_discovery_and_recovery(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Discover late channels once, keep stable IDs and remove listeners on unload."""
    data = {SNMP_OID_BATTERY_CAPACITY: 82, SNMP_OID_AMBIENT_TEMPERATURE: 30, COUNT: 0}
    api = api_for(data)
    coord = entry.runtime_data = SnmpCoordinator(hass, entry, api)
    coord.device_identifier = "ups"
    added = []
    with patch("custom_components.eaton_ups.environment.monotonic") as clock:
        clock.return_value = 1
        await coord.async_refresh()
        await sensor.async_setup_entry(hass, entry, added.extend)
        await binary_sensor.async_setup_entry(hass, entry, added.extend)
        assert len(added) == 20
        assert api.get.await_count == 3
        data.update(LAYOUT | VALUES)
        clock.return_value = 300
        await coord.async_refresh()
        assert len(added) == 20
        assert api.get.await_count == 5
        clock.return_value = 301
        await coord.async_refresh()
        assert len(added) == 23
        by_oid = {entity.unique_id: entity for entity in added}
        temp = by_oid["eaton_ups_ups_" + TEMP]
        humidity = by_oid["eaton_ups_ups_" + HUMIDITY]
        digital = by_oid["eaton_ups_ups_" + DIGITAL]
        assert temp.device_class == SensorDeviceClass.TEMPERATURE
        assert temp.native_unit_of_measurement == UnitOfTemperature.CELSIUS
        assert temp.native_value == 21.1
        assert temp.translation_placeholders == {"index": "1.1"}
        assert humidity.device_class == SensorDeviceClass.HUMIDITY
        assert humidity.native_unit_of_measurement == PERCENTAGE
        assert humidity.state_class == SensorStateClass.MEASUREMENT
        assert humidity.native_value == 47.8
        assert digital.is_on is False
        for entity in (temp, humidity, digital):
            entry.async_on_unload(
                coord.async_add_listener(entity._handle_coordinator_update)
            )
        with patch("homeassistant.helpers.entity.Entity.async_write_ha_state"):
            data[f"{EMP}.1.4.1.1.1"] = 3
            await coord.async_refresh()
            assert temp.native_value is humidity.native_value is digital.is_on is None
            data.update({f"{EMP}.1.4.1.1.1": 2, TEMP: 0, HUMIDITY: 0, DIGITAL: 1})
            await coord.async_refresh()
            assert temp.native_value == humidity.native_value == 0
            assert digital.is_on is True
            assert len(added) == 23
        await entry._async_process_on_unload(hass)
        data[f"{XUPS}.4.0"] = 50
        clock.return_value = 610
        await coord.async_refresh()
        assert len(added) == 23


async def test_contact_entity(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Only legacy raw contact states have open/closed semantics."""
    api = api_for({f"{XUPS}.7.0": 1, CONTACT: 3})
    coord = entry.runtime_data = SnmpCoordinator(hass, entry, api)
    coord.device_identifier = "ups"
    await coord.async_refresh()
    added = []
    await binary_sensor.async_setup_entry(hass, entry, added.extend)
    [contact] = [e for e in added if e.device_class == BinarySensorDeviceClass.OPENING]
    assert contact.is_on is True
    assert contact.translation_placeholders == {"index": "1"}
    assert contact.unique_id == "eaton_ups_ups_" + CONTACT
    await entry._async_process_on_unload(hass)


@pytest.mark.parametrize(
    "error", [RuntimeError("agent"), PySnmpError("transport"), TimeoutError()]
)
async def test_environment_error_isolated(
    hass: HomeAssistant, entry: ConfigEntry, error: Exception
) -> None:
    """A failed probe read must not affect regular readings or alarm handling."""
    data = {
        SNMP_OID_BATTERY_CAPACITY: 82,
        SNMP_OID_ALARMS_PRESENT: 0,
        SNMP_OID_AMBIENT_TEMPERATURE: 30,
    }
    api = api_for(data)
    lookup = api.get.side_effect

    def get(oids, *, timeout=None, discover=False):
        if COUNT in oids:
            assert timeout == 2
            raise error
        return lookup(oids)

    api.get.side_effect = get
    coord = SnmpCoordinator(hass, entry, api)
    await coord.async_refresh()
    assert coord.last_update_success and coord.data == data
    assert decode_alarms(coord.data).complete


async def test_unresponsive_probe_does_not_hide_other_readings(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Keep the other channels, battery and alarm data through a probe timeout."""
    second = f"{EMP}.2.3.1.3.2.1"
    data = {
        **LAYOUT,
        **VALUES,
        COUNT: 2,
        f"{EMP}.1.4.1.1.2": 2,
        f"{EMP}.1.4.1.3.2": 1,
        f"{EMP}.2.3.1.4.2.1": 2,
        second: 250,
        SNMP_OID_BATTERY_CAPACITY: 92,
        SNMP_OID_ALARMS_PRESENT: 0,
    }
    api = api_for(data)
    lookup = api.get.side_effect
    coord = SnmpCoordinator(hass, entry, api)
    await coord.async_refresh()
    assert coord.data["environment"][TEMP].value == 21.1
    data[SNMP_OID_BATTERY_CAPACITY] = 91
    data[second] = 249

    async def get(oids, **kwargs):
        if TEMP in oids:
            await asyncio.Event().wait()
        return lookup(oids)

    api.get.side_effect = get
    with patch("custom_components.eaton_ups.environment._TIMEOUT", 0.1):
        await coord.async_refresh()
    assert coord.last_update_success
    assert coord.data[SNMP_OID_BATTERY_CAPACITY] == 91
    assert decode_alarms(coord.data).complete
    assert set(coord.data["environment"]) == {second}
    assert coord.data["environment"][second].value == 24.9


def test_environment_translations() -> None:
    """The displayed names must identify the channel on every platform."""
    root = Path(sensor.__file__).parent
    for filename in ("strings.json", "translations/en.json", "translations/de.json"):
        entities = json.loads((root / filename).read_text(encoding="utf-8"))["entity"]
        for key in ("emp_temperature", "emp_humidity", "emp_input", "emp_contact"):
            platform = (
                "binary_sensor" if key in ("emp_input", "emp_contact") else "sensor"
            )
            assert "{index}" in entities[platform][key]["name"]
        for key in ("ambient_humidity", "remote_temperature", "remote_humidity"):
            assert entities["sensor"][key]["name"]
