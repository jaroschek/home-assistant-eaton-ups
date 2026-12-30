"""Read optional Eaton environmental probes independently of UPS alarms."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from time import monotonic
from typing import TypeGuard

from homeassistant.const import UnitOfTemperature
from homeassistant.util.unit_conversion import TemperatureConverter
from pysnmp.error import PySnmpError

from .api import SnmpApi
from .const import (
    SNMP_OID_AMBIENT_HUMIDITY,
    SNMP_OID_CONTACT_COUNT,
    SNMP_OID_CONTACT_STATE,
    SNMP_OID_REMOTE_HUMIDITY,
    SNMP_OID_REMOTE_TEMPERATURE,
    SNMP_OID_SENSOR_COUNT,
    SNMP_OID_SENSOR_STATUS,
    SNMP_OID_TEMPERATURE_UNIT,
    SNMP_SENSOR_ROOT,
)

_LOGGER = logging.getLogger(__name__)
_DISCOVERY_INTERVAL = 300
_TIMEOUT = 2
_SCALARS = (
    SNMP_OID_AMBIENT_HUMIDITY,
    SNMP_OID_REMOTE_TEMPERATURE,
    SNMP_OID_REMOTE_HUMIDITY,
    SNMP_OID_CONTACT_COUNT,
    SNMP_OID_SENSOR_COUNT,
)
# Use the TemperatureUnitType enum in EATON-SENSOR-MIB (2022-05-06).
# The temperatureUnit description lists conflicting codes. All units use tenths.
_UNITS = {
    0: UnitOfTemperature.KELVIN,
    1: UnitOfTemperature.CELSIUS,
    2: UnitOfTemperature.FAHRENHEIT,
}


@dataclass(frozen=True, slots=True)
class EnvironmentalReading:
    """Identify a measurement by its OID and label it independently of its value."""

    key: str
    value: int | float | bool
    index: str = ""


def _integer(value: object, low: int, high: int) -> TypeGuard[int]:
    """Reject missing readings, invalid types and out-of-range values."""
    return type(value) is int and low <= value <= high


def _connected(status: object) -> bool:
    """Only communicationOK(2) confirms a current measurement."""
    return type(status) is int and status == 2


def _temperature(raw: int, unit: object) -> float | None:
    """Normalize indexed temperatures to Celsius, including subzero readings."""
    if type(unit) is not int or unit not in _UNITS:
        return None
    celsius = TemperatureConverter.convert(
        raw / 10, _UNITS[unit], UnitOfTemperature.CELSIUS
    )
    return round(celsius, 2) if -100 <= celsius <= 200 else None


@dataclass(frozen=True, slots=True)
class _Channel:
    """Value, communication and enable OIDs for the same indexed channel."""

    key: str
    index: str
    value_oid: str
    status_oid: str
    enabled_oid: str

    def decode(self, data: dict, unit: object) -> EnvironmentalReading | None:
        """Ignore disabled channels and readings retained after communication loss."""
        status = data.get(self.status_oid)
        enabled = data.get(self.enabled_oid, 1)
        raw = data.get(self.value_oid)
        if not _connected(status) or type(enabled) is not int or enabled != 1:
            return None
        if type(raw) is not int:
            return None
        if self.key == "emp_temperature":
            value = _temperature(raw, unit)
        elif self.key == "emp_humidity":
            value = raw / 10 if 0 <= raw <= 1000 else None
        else:
            value = bool(raw) if raw in (0, 1) else None
        if value is None:
            return None
        return EnvironmentalReading(self.key, value, self.index)


def _channels(layout: dict, sensor: int) -> list[_Channel]:
    """Build bounded, exact requests using the two indices in EATON-SENSOR-MIB."""
    if not _connected(layout.get(f"{SNMP_OID_SENSOR_STATUS}.{sensor}")):
        return []
    channels = []
    # Measurement group, sensor count column, communication status column.
    for key, group, count_column, status_column in (
        ("emp_temperature", 2, 3, 4),
        ("emp_humidity", 3, 4, 4),
        ("emp_input", 4, 5, 5),
    ):
        count = layout.get(f"{SNMP_SENSOR_ROOT}.1.4.1.{count_column}.{sensor}")
        if not _integer(count, 1, 2):
            continue
        root = f"{SNMP_SENSOR_ROOT}.{group}"
        for channel in range(1, count + 1):
            index = f"{sensor}.{channel}"
            channels.append(
                _Channel(
                    key,
                    index,
                    f"{root}.3.1.3.{index}",
                    f"{root}.3.1.{status_column}.{index}",
                    f"{root}.2.1.2.{index}",
                )
            )
    return channels


class EnvironmentReader:
    """Discover optional OIDs periodically and refresh supported readings every poll."""

    def __init__(self, api: SnmpApi) -> None:
        """Keep discovery state local to this UPS connection."""
        self._api = api
        self._next_discovery = 0.0
        self._supported: tuple[str, ...] = ()

    async def read(self) -> dict[str, EnvironmentalReading]:
        """Limit optional requests and never reuse a previous measurement."""
        readings: dict[str, EnvironmentalReading] = {}
        discover = monotonic() >= self._next_discovery
        oids = _SCALARS if discover else self._supported
        if not oids:
            return readings
        try:
            async with asyncio.timeout(_TIMEOUT):
                if discover:
                    self._next_discovery = monotonic() + _DISCOVERY_INTERVAL
                data = await self._api.get(oids, timeout=_TIMEOUT, discover=discover)
                count = data.get(SNMP_OID_SENSOR_COUNT)
                indexed = _integer(count, 1, 3)
                if discover:
                    # Modern cards may also return the first probe's legacy OIDs.
                    candidates = (
                        (SNMP_OID_AMBIENT_HUMIDITY, SNMP_OID_SENSOR_COUNT)
                        if indexed
                        else _SCALARS
                    )
                    self._supported = tuple(
                        oid
                        for oid in candidates
                        if oid in data
                        and (
                            oid not in (SNMP_OID_CONTACT_COUNT, SNMP_OID_SENSOR_COUNT)
                            or data[oid] != 0
                        )
                    )
                humidity = data.get(SNMP_OID_AMBIENT_HUMIDITY)
                if _integer(humidity, 0, 100):
                    readings[SNMP_OID_AMBIENT_HUMIDITY] = EnvironmentalReading(
                        "ambient_humidity", humidity
                    )

                if indexed:
                    await self._read_sensors(count, readings)
                elif _integer(count, 0, 0) or (
                    count is None and SNMP_OID_SENSOR_COUNT not in self._supported
                ):
                    await self._read_legacy(data, readings)
        except (RuntimeError, PySnmpError, TimeoutError) as err:
            _LOGGER.debug("Could not finish environmental readings: %s", err)
        return readings

    async def _read_legacy(
        self, data: dict, readings: dict[str, EnvironmentalReading]
    ) -> None:
        """Read whole degrees, whole percent and the legacy probe's contacts."""
        for oid, key, low, high in (
            (SNMP_OID_REMOTE_TEMPERATURE, "remote_temperature", -100, 200),
            (SNMP_OID_REMOTE_HUMIDITY, "remote_humidity", 0, 100),
        ):
            value = data.get(oid)
            if _integer(value, low, high):
                readings[oid] = EnvironmentalReading(key, value)
        count = data.get(SNMP_OID_CONTACT_COUNT)
        if not _integer(count, 1, 2):
            return
        oids = [f"{SNMP_OID_CONTACT_STATE}.{index}" for index in range(1, count + 1)]
        values = await self._api.get(oids, timeout=_TIMEOUT)
        for index, oid in enumerate(oids, 1):
            state = values.get(oid)
            if _integer(state, 1, 4):
                readings[oid] = EnvironmentalReading(
                    "emp_contact", state in (1, 3), str(index)
                )

    async def _read_sensors(
        self, count: int, readings: dict[str, EnvironmentalReading]
    ) -> None:
        """Read the layout once and isolate failures of individual sensors."""
        oids = [SNMP_OID_TEMPERATURE_UNIT]
        for sensor in range(1, count + 1):
            oids.extend(
                f"{SNMP_SENSOR_ROOT}.1.4.1.{column}.{sensor}" for column in (1, 3, 4, 5)
            )
        layout = await self._api.get(oids, timeout=_TIMEOUT)
        await asyncio.gather(
            *(
                self._read_channels(sensor, layout, readings)
                for sensor in range(1, count + 1)
            )
        )

    async def _read_channels(
        self, sensor: int, layout: dict, readings: dict[str, EnvironmentalReading]
    ) -> None:
        """Publish this sensor's values without waiting for slower probes."""
        channels = _channels(layout, sensor)
        if not channels:
            return
        oids = [
            oid
            for channel in channels
            for oid in (channel.value_oid, channel.status_oid, channel.enabled_oid)
        ]
        try:
            data = await self._api.get(oids, timeout=_TIMEOUT)
        except (RuntimeError, PySnmpError, TimeoutError) as err:
            _LOGGER.debug("Could not read environmental sensor %s: %s", sensor, err)
            return
        for channel in channels:
            if reading := channel.decode(data, layout.get(SNMP_OID_TEMPERATURE_UNIT)):
                readings[channel.value_oid] = reading
