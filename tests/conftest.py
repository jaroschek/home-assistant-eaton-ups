"""Local Home Assistant fixtures for the Eaton regression tests."""

from collections.abc import AsyncGenerator
from pathlib import Path
from types import MappingProxyType
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntries, ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.eaton_ups.const import (
    SNMP_OID_IDENT_SERIAL_NUMBER,
    SNMP_OID_IDENT_SYSTEM_NAME,
)
from custom_components.eaton_ups.coordinator import SnmpCoordinator


@pytest.fixture
async def hass(tmp_path: Path) -> AsyncGenerator[HomeAssistant]:
    """Provide Home Assistant without starting integrations or writing config."""
    instance = HomeAssistant(str(tmp_path))
    instance.config_entries = ConfigEntries(instance, {})
    await instance.config_entries.async_initialize()
    with patch.object(instance.config_entries, "_async_schedule_save"):
        yield instance
        await instance.async_stop(force=True)


@pytest.fixture
def entry(hass: HomeAssistant) -> ConfigEntry:
    """Provide an SNMPv1 entry in the same state as during async_setup_entry."""
    config_entry = ConfigEntry(
        domain="eaton_ups",
        title="Eaton",
        data={"host": "192.0.2.1", "version": "1", "community": "public"},
        options={},
        source="user",
        state=ConfigEntryState.SETUP_IN_PROGRESS,
        version=1,
        minor_version=1,
        unique_id="test-device",
        discovery_keys=MappingProxyType({}),
        subentries_data=None,
    )
    hass.config_entries._entries[config_entry.entry_id] = config_entry
    return config_entry


@pytest.fixture
def coordinator(hass: HomeAssistant, entry: ConfigEntry) -> SnmpCoordinator:
    """Provide entity data independently of the coordinator implementation."""
    instance = MagicMock(spec=SnmpCoordinator)
    instance.hass = hass
    instance.config_entry = entry
    instance.last_update_success = True
    instance.device_identifier = "serial"
    instance.data = {
        SNMP_OID_IDENT_SERIAL_NUMBER: "serial",
        SNMP_OID_IDENT_SYSTEM_NAME: "UPS",
    }
    return instance


@pytest.fixture
async def registries(
    hass: HomeAssistant,
) -> tuple[dr.DeviceRegistry, er.EntityRegistry]:
    """Load empty, in-memory registries for device and entity upgrade tests."""
    dr.async_setup(hass)
    await dr.async_load(hass, load_empty=True)
    await er.async_load(hass, load_empty=True)
    return dr.async_get(hass), er.async_get(hass)
