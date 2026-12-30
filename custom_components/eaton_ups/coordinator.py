"""Eaton UPS coordinator."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from pysnmp.error import PySnmpError

from .alarms import ALARM_TABLE_ENDS, MAX_ALARM_ROWS
from .api import SnmpApi
from .const import (
    ALARM_TABLES,
    DOMAIN,
    SNMP_IDENT_OIDS,
    SNMP_OID_ALARMS_PRESENT,
    SNMP_OID_ALARMS_PRESENT_XUPS,
    SNMP_OID_AMBIENT_TEMPERATURE,
    SNMP_OID_BATTERY_ABM_STATUS,
    SNMP_OID_BATTERY_AGED,
    SNMP_OID_BATTERY_CAPACITY,
    SNMP_OID_BATTERY_CURRENT,
    SNMP_OID_BATTERY_FAILURE,
    SNMP_OID_BATTERY_LAST_REPLACED,
    SNMP_OID_BATTERY_LOW_CAPACITY,
    SNMP_OID_BATTERY_NOT_PRESENT,
    SNMP_OID_BATTERY_REMAINING,
    SNMP_OID_BATTERY_TEST_STATUS,
    SNMP_OID_BATTERY_VOLTAGE,
    SNMP_OID_CONFIG_LOW_BATTERY_TIME,
    SNMP_OID_INPUT_CURRENT,
    SNMP_OID_INPUT_FREQUENCY,
    SNMP_OID_INPUT_FREQUENCY_RFC1628,
    SNMP_OID_INPUT_NAME,
    SNMP_OID_INPUT_NUM_PHASES,
    SNMP_OID_INPUT_PHASE,
    SNMP_OID_INPUT_SOURCE,
    SNMP_OID_INPUT_STATUS,
    SNMP_OID_INPUT_VOLTAGE,
    SNMP_OID_INPUT_WATTS,
    SNMP_OID_OUTPUT_CUMULATIVE_ENERGY,
    SNMP_OID_OUTPUT_CURRENT,
    SNMP_OID_OUTPUT_LOAD,
    SNMP_OID_OUTPUT_LOAD_TOTAL,
    SNMP_OID_OUTPUT_NAME,
    SNMP_OID_OUTPUT_NUM_PHASES,
    SNMP_OID_OUTPUT_PHASE,
    SNMP_OID_OUTPUT_SOURCE,
    SNMP_OID_OUTPUT_STATUS,
    SNMP_OID_OUTPUT_VOLTAGE,
    SNMP_OID_OUTPUT_WATTS,
)
from .environment import EnvironmentReader
from .settings import update_interval

_LOGGER = logging.getLogger(__name__)

# Limit optional reads to one minimum polling interval in total.
_DIAGNOSTIC_TIMEOUT = 5
_DIAGNOSTIC_SCALARS = (
    SNMP_OID_ALARMS_PRESENT,
    SNMP_OID_ALARMS_PRESENT_XUPS,
    SNMP_OID_CONFIG_LOW_BATTERY_TIME,
    SNMP_OID_AMBIENT_TEMPERATURE,
)


class SnmpCoordinator(DataUpdateCoordinator):
    """Data update coordinator."""

    device_identifier: str

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: SnmpApi) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(seconds=update_interval(entry.data)),
        )
        self._api = api
        self._environment = EnvironmentReader(api)
        self._seen_alarm_counts: set[str] = set()

        self._base_oids = [
            *SNMP_IDENT_OIDS,
            SNMP_OID_INPUT_FREQUENCY,
            SNMP_OID_INPUT_FREQUENCY_RFC1628,
            SNMP_OID_INPUT_NUM_PHASES,
            SNMP_OID_INPUT_SOURCE,
            SNMP_OID_INPUT_STATUS,
            SNMP_OID_OUTPUT_NUM_PHASES,
            SNMP_OID_OUTPUT_SOURCE,
            SNMP_OID_OUTPUT_CUMULATIVE_ENERGY,
            SNMP_OID_OUTPUT_STATUS,
            SNMP_OID_BATTERY_REMAINING,
            SNMP_OID_BATTERY_VOLTAGE,
            SNMP_OID_BATTERY_CURRENT,
            SNMP_OID_BATTERY_CAPACITY,
            SNMP_OID_BATTERY_ABM_STATUS,
            SNMP_OID_BATTERY_LAST_REPLACED,
            SNMP_OID_BATTERY_FAILURE,
            SNMP_OID_BATTERY_NOT_PRESENT,
            SNMP_OID_BATTERY_AGED,
            SNMP_OID_BATTERY_LOW_CAPACITY,
            SNMP_OID_BATTERY_TEST_STATUS,
        ]

    async def _update_data(self) -> dict:
        """Fetch the latest data from the source."""
        try:
            data = await self._api.get(self._base_oids)

            input_count = data.get(SNMP_OID_INPUT_NUM_PHASES, 0)
            if input_count > 0:
                for result in await self._api.get_bulk(
                    [
                        SNMP_OID_INPUT_PHASE.replace("index", ""),
                        SNMP_OID_INPUT_VOLTAGE.replace("index", ""),
                        SNMP_OID_INPUT_CURRENT.replace("index", ""),
                        SNMP_OID_INPUT_WATTS.replace("index", ""),
                        SNMP_OID_INPUT_NAME.replace("index", ""),
                    ],
                    input_count,
                ):
                    data.update(result)

            output_count = data.get(SNMP_OID_OUTPUT_NUM_PHASES, 0)
            if output_count > 0:
                for result in await self._api.get_bulk(
                    [
                        SNMP_OID_OUTPUT_PHASE.replace("index", ""),
                        SNMP_OID_OUTPUT_VOLTAGE.replace("index", ""),
                        SNMP_OID_OUTPUT_CURRENT.replace("index", ""),
                        SNMP_OID_OUTPUT_WATTS.replace("index", ""),
                        SNMP_OID_OUTPUT_NAME.replace("index", ""),
                        SNMP_OID_OUTPUT_LOAD.replace("index", ""),
                    ],
                    output_count,
                ):
                    data.update(result)

        except (RuntimeError, PySnmpError) as err:
            raise UpdateFailed(err) from err

        # Older Network-MS cards can expose only the UPS-wide load. Keep the
        # main GET unchanged and avoid extra requests on phase-aware cards.
        if (
            output_count == 1
            and data.get(SNMP_OID_OUTPUT_LOAD.replace("index", "1")) is None
        ):
            try:
                data.update(
                    await self._api.get([SNMP_OID_OUTPUT_LOAD_TOTAL], timeout=2)
                )
            except (RuntimeError, PySnmpError, TimeoutError) as err:
                _LOGGER.debug("Could not read the optional UPS output load: %s", err)

        # A slow probe must not consume the time reserved for alarm tables.
        _, readings = await asyncio.gather(
            self._update_diagnostics(data), self._environment.read()
        )
        if readings:
            data["environment"] = readings
        return data

    async def _update_diagnostics(self, data: dict) -> None:
        """Keep the regular readings even when optional diagnostics fail."""
        try:
            async with asyncio.timeout(_DIAGNOSTIC_TIMEOUT):
                await self._read_diagnostics(data)
        except (RuntimeError, PySnmpError, TimeoutError) as err:
            _LOGGER.debug("Could not finish UPS diagnostics poll: %s", err)

    async def _read_diagnostics(self, data: dict) -> None:
        """Read optional scalars together and walk only populated alarm tables."""
        data.update(
            await self._api.get(_DIAGNOSTIC_SCALARS, timeout=_DIAGNOSTIC_TIMEOUT)
        )
        tables = []
        for count_oid, prefix in ALARM_TABLES:
            count = data.get(count_oid)
            if type(count) is int and 0 <= count <= MAX_ALARM_ROWS:
                self._seen_alarm_counts.add(count_oid)
                if count:
                    tables.append(self._read_alarm_table(data, prefix, count))
            elif count_oid in self._seen_alarm_counts:
                # Missing after previously reporting is different from unsupported.
                data[count_oid] = None
        if tables:
            await asyncio.gather(*tables)

    async def _read_alarm_table(self, data: dict, prefix: str, count: int) -> None:
        """Publish confirmed rows immediately and record clean early ends separately."""
        received = 0
        try:
            async for oid, value in self._api.iter_column(
                prefix, count, timeout=_DIAGNOSTIC_TIMEOUT
            ):
                data[oid] = value
                received += 1
        except (RuntimeError, PySnmpError, TimeoutError) as err:
            _LOGGER.debug("Could not read UPS alarm table %s: %s", prefix, err)
        else:
            if 0 < received < count:
                data.setdefault(ALARM_TABLE_ENDS, set()).add(prefix)

    async def _async_update_data(self) -> dict:
        """Fetch the latest data from the source."""
        return await self._update_data()
