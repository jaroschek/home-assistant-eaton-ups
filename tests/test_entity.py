"""Tests for UPS device identifier fallbacks."""

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components import eaton_ups as integration
from custom_components.eaton_ups import binary_sensor
from custom_components.eaton_ups.const import (
    DOMAIN,
    SNMP_OID_BATTERY_FAILURE,
    SNMP_OID_IDENT_SERIAL_NUMBER,
    SNMP_OID_OUTPUT_CUMULATIVE_ENERGY,
)
from custom_components.eaton_ups.sensor import SnmpOutputCumulativeEnergySensorEntity

SERIAL = SNMP_OID_IDENT_SERIAL_NUMBER
UPS_NAME = "1.3.6.1.2.1.33.1.1.5.0"
Registries = tuple[dr.DeviceRegistry, er.EntityRegistry]


def register_device(
    registry: dr.DeviceRegistry, entry: ConfigEntry, info: dr.DeviceInfo
) -> dr.DeviceEntry:
    """Register real metadata on both sides of the DeviceInfo dataclass change."""
    if hasattr(registry, "async_get_or_create_from_info"):
        return registry.async_get_or_create_from_info(
            config_entry_id=entry.entry_id, device_info=info
        )
    return registry.async_get_or_create(config_entry_id=entry.entry_id, **info)


async def setup_ups(hass: HomeAssistant, entry: ConfigEntry, data: dict) -> None:
    """Exercise integration setup up to the point of platform registration."""
    with (
        patch.object(integration, "async_get_snmp_engine", AsyncMock()),
        patch.object(integration.SnmpApi, "setup", AsyncMock()),
        patch.object(integration.SnmpApi, "get", AsyncMock(return_value=data)),
        patch.object(hass.config_entries, "async_forward_entry_setups", AsyncMock()),
    ):
        assert await integration.async_setup_entry(hass, entry)


@pytest.mark.parametrize("serial", ["SN_123", "", None, 0])
async def test_identifier_fallbacks(
    hass: HomeAssistant,
    entry: ConfigEntry,
    registries: Registries,
    serial: str | int | None,
) -> None:
    """The editable upsIdentName and host must never identify a new device."""
    await setup_ups(hass, entry, {SERIAL: serial, UPS_NAME: "Rack"})
    entity = SnmpOutputCumulativeEnergySensorEntity(entry.runtime_data)
    info = entity.device_info
    fields = info if isinstance(info, dict) else info.as_dict()
    expected = str(serial) if serial not in (None, "") else entry.entry_id
    assert entity.identifier == expected
    assert fields["identifiers"] == {(DOMAIN, expected)}
    entry.runtime_data.data[SERIAL] = "changed"
    assert entity.identifier == expected


@pytest.mark.parametrize("previous", ["", "SN_123", "old host", "UPS label"])
async def test_upgrade_preserves_registries(
    hass: HomeAssistant,
    entry: ConfigEntry,
    registries: Registries,
    previous: str,
) -> None:
    """Retain the device, entity IDs and user customizations across two setups."""
    devices, entities = registries
    device = register_device(
        devices, entry, dr.DeviceInfo(identifiers={(DOMAIN, previous)}, name="UPS")
    )
    old_entries = []
    for domain, oid in [
        ("sensor", SNMP_OID_OUTPUT_CUMULATIVE_ENERGY),
        ("binary_sensor", SNMP_OID_BATTERY_FAILURE),
    ]:
        old = entities.async_get_or_create(
            domain,
            DOMAIN,
            f"{DOMAIN}_{previous}_{oid}",
            config_entry=entry,
            device_id=device.id,
            suggested_object_id="my_ups",
        )
        old_entries.append(entities.async_update_entity(old.entity_id, name="Custom"))

    for label in ("UPS label", "Renamed"):
        await setup_ups(hass, entry, {SERIAL: "", UPS_NAME: label})
        coordinator = entry.runtime_data
        for old, entity in zip(
            old_entries,
            [
                SnmpOutputCumulativeEnergySensorEntity(coordinator),
                binary_sensor.SnmpBatteryFailureSensorEntity(coordinator),
            ],
            strict=True,
        ):
            current = register_device(devices, entry, entity.device_info)
            assert current.id == device.id
            assert current.identifiers == {(DOMAIN, previous or entry.entry_id)}
            registered = entities.async_get_or_create(
                old.domain,
                DOMAIN,
                entity.unique_id,
                config_entry=entry,
                device_id=current.id,
                suggested_object_id="my_ups",
            )
            assert registered.entity_id == old.entity_id
            assert registered.id == old.id
            assert registered.name == "Custom"
    assert len(er.async_entries_for_config_entry(entities, entry.entry_id)) == 2
    assert len(dr.async_entries_for_config_entry(devices, entry.entry_id)) == 1
