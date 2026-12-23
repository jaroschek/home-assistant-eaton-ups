"""Text metadata and device names across Home Assistant versions."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pysnmp.hlapi.v3arch.asyncio import SnmpEngine
from pysnmp.proto.rfc1902 import ObjectName, OctetString

from custom_components.eaton_ups import api as api_module
from custom_components.eaton_ups import binary_sensor, sensor
from custom_components.eaton_ups.api import SnmpApi
from custom_components.eaton_ups.const import (
    SNMP_OID_BATTERY_CAPACITY,
    SNMP_OID_BATTERY_FAILURE,
    SNMP_OID_IDENT_FIRMWARE_VERSION,
    SNMP_OID_IDENT_FIRMWARE_VERSION_XUPS,
    SNMP_OID_IDENT_PART_NUMBER,
    SNMP_OID_IDENT_PRODUCT_NAME,
    SNMP_OID_IDENT_PRODUCT_NAME_XUPS,
    SNMP_OID_IDENT_SERIAL_NUMBER,
    SNMP_OID_IDENT_UPS_NAME,
)
from custom_components.eaton_ups.coordinator import SnmpCoordinator
from custom_components.eaton_ups.sensor import SnmpOutputCumulativeEnergySensorEntity

SERIAL = SNMP_OID_IDENT_SERIAL_NUMBER


async def test_get_text_preserves_metadata() -> None:
    """Preserve text formatting even when a serial or version looks numeric."""
    api = SnmpApi(MagicMock(spec=SnmpEngine))
    api._credentials = MagicMock()
    api._target = MagicMock()
    reply = (
        None,
        0,
        0,
        [
            (ObjectName(SNMP_OID_IDENT_SERIAL_NUMBER), OctetString("00123")),
            (ObjectName(SNMP_OID_IDENT_FIRMWARE_VERSION), OctetString("2.10")),
            (ObjectName(SNMP_OID_BATTERY_CAPACITY), OctetString("2.10")),
        ],
    )
    with patch.object(api_module.hlapi, "get_cmd", AsyncMock(return_value=reply)):
        assert await api.get([str(key) for key, _ in reply[3]]) == {
            SNMP_OID_IDENT_SERIAL_NUMBER: "00123",
            SNMP_OID_IDENT_FIRMWARE_VERSION: "2.10",
            SNMP_OID_BATTERY_CAPACITY: 2.1,
        }


async def test_ups_name_is_not_a_serial_number(coordinator: SnmpCoordinator) -> None:
    """An editable UPS label can be used as a display name only."""
    coordinator.data = {SNMP_OID_IDENT_UPS_NAME: "Rack"}
    info = SnmpOutputCumulativeEnergySensorEntity(coordinator).device_info
    fields = info if isinstance(info, dict) else info.as_dict()
    assert fields["name"] == "Rack"
    assert fields["serial_number"] is None


async def test_numeric_firmware_on_both_platforms(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: SnmpCoordinator,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Register all fixed entities and create an alert without deprecated key reads."""
    dr.async_setup(hass)
    await dr.async_load(hass, load_empty=True)
    devices = dr.async_get(hass)
    coordinator.data = {
        SERIAL: 123,
        SNMP_OID_IDENT_FIRMWARE_VERSION: 214,
        SNMP_OID_IDENT_PART_NUMBER: 42,
        SNMP_OID_BATTERY_FAILURE: 1,
    }
    entry.runtime_data = coordinator
    added = []
    await sensor.async_setup_entry(hass, entry, added.extend)
    with patch.object(binary_sensor.persistent_notification, "create") as create:
        await binary_sensor.async_setup_entry(hass, entry, added.extend)
        create.assert_called_once()
        assert "Eaton" in create.call_args.args[1]
    assert len(added) == 19
    assert len({entity.unique_id for entity in added}) == len(added)
    for entity in added:
        if hasattr(devices, "async_get_or_create_from_info"):
            device = devices.async_get_or_create_from_info(
                config_entry_id=entry.entry_id, device_info=entity.device_info
            )
        else:
            device = devices.async_get_or_create(
                config_entry_id=entry.entry_id, **entity.device_info
            )
        assert device.sw_version == "214"
        assert device.model == "42"
        assert device.serial_number == "123"
    assert "DeviceInfo[" not in caplog.text


@pytest.mark.parametrize(
    ("field", "oid"),
    [
        pytest.param("model", SNMP_OID_IDENT_PART_NUMBER, id="model"),
        pytest.param("serial_number", SERIAL, id="serial-number"),
        pytest.param("sw_version", SNMP_OID_IDENT_FIRMWARE_VERSION, id="sw-version"),
        pytest.param(
            "sw_version", SNMP_OID_IDENT_FIRMWARE_VERSION_XUPS, id="sw-version-xups"
        ),
    ],
)
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(214, "214", id="int"),
        pytest.param(2.14, "2.14", id="float"),
        pytest.param("02.14", "02.14", id="str"),
    ],
)
async def test_device_info_fields_are_text(
    coordinator: SnmpCoordinator,
    field: str,
    oid: str,
    value: float | str,
    expected: str,
) -> None:
    """The device registry requires text, and SNMP values can be numbers."""
    coordinator.data = {oid: value}
    sensor = SnmpOutputCumulativeEnergySensorEntity(coordinator)
    info = sensor.device_info
    assert (info[field] if isinstance(info, dict) else getattr(info, field)) == expected


async def test_device_info_missing_fields_stay_none(
    coordinator: SnmpCoordinator,
) -> None:
    """Missing values must not become the text 'None'."""
    coordinator.data = {SNMP_OID_IDENT_FIRMWARE_VERSION: ""}
    device_info = SnmpOutputCumulativeEnergySensorEntity(coordinator).device_info
    fields = device_info if isinstance(device_info, dict) else device_info.as_dict()
    assert fields["model"] is None
    assert fields["sw_version"] is None


@pytest.mark.parametrize(
    ("part_number", "eaton_model", "standard_model", "expected"),
    [
        ("9PX8KI", "Eaton 9PX 8000i", "9PX", "9PX8KI"),
        (None, "Eaton 9PX 8000i", "9PX", "Eaton 9PX 8000i"),
        ("", None, "9PX", "9PX"),
        (None, None, None, None),
    ],
)
async def test_device_model_fallback(
    coordinator: SnmpCoordinator,
    part_number: str | None,
    eaton_model: str | None,
    standard_model: str | None,
    expected: str | None,
) -> None:
    """Retain the product code when available and use model text on older cards."""
    coordinator.data.update(
        {
            SNMP_OID_IDENT_PART_NUMBER: part_number,
            SNMP_OID_IDENT_PRODUCT_NAME: eaton_model,
            SNMP_OID_IDENT_PRODUCT_NAME_XUPS: standard_model,
        }
    )
    entity = SnmpOutputCumulativeEnergySensorEntity(coordinator)
    info = entity.device_info
    fields = info if isinstance(info, dict) else info.as_dict()
    assert fields["model"] == expected
    assert fields["identifiers"] == {("eaton_ups", "serial")}
    assert entity.device_name == "UPS"
