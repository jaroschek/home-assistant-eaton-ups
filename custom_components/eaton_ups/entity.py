"""Definition of base Eaton UPS Entity."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_BATTERY_LEVEL
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    DOMAIN,
    MANUFACTURER,
    SNMP_OID_BATTERY_CAPACITY,
    SNMP_OID_IDENT_FIRMWARE_VERSION,
    SNMP_OID_IDENT_FIRMWARE_VERSION_XUPS,
    SNMP_OID_IDENT_PART_NUMBER,
    SNMP_OID_IDENT_PRODUCT_NAME,
    SNMP_OID_IDENT_PRODUCT_NAME_XUPS,
    SNMP_OID_IDENT_SERIAL_NUMBER,
    SNMP_OID_IDENT_SERIAL_NUMBER_XUPS,
    SNMP_OID_IDENT_SYSTEM_NAME,
)
from .coordinator import SnmpCoordinator
from .environment import EnvironmentalReading


@callback
def async_discover_environment(
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
    factory: Callable[[SnmpCoordinator, str, EnvironmentalReading], SnmpEntity],
    *,
    binary: bool,
) -> None:
    """Create each available probe once, including probes added after startup."""
    coordinator: SnmpCoordinator = entry.runtime_data
    discovered: set[str] = set()

    @callback
    def discover() -> None:
        """Publish only channels with a valid reading for this platform."""
        if not coordinator.last_update_success:
            return
        added = []
        for oid, reading in coordinator.data.get("environment", {}).items():
            if oid in discovered or isinstance(reading.value, bool) != binary:
                continue
            added.append(factory(coordinator, oid, reading))
            discovered.add(oid)
        if added:
            async_add_entities(added)

    discover()
    entry.async_on_unload(coordinator.async_add_listener(discover))


class SnmpEntity(CoordinatorEntity[SnmpCoordinator]):
    """Base class for Eaton UPS entities."""

    _name_oid: str | None = None
    _value_oid: str | None = None

    _name_prefix: str = ""
    _name_suffix: str = ""

    def __init__(self, coordinator: SnmpCoordinator, index: str = "") -> None:
        """Initialize an Eaton UPS entity."""
        super().__init__(coordinator)

        device_name = self.device_name
        if self._name_oid is not None and index != "":
            self._name_oid = self._name_oid.replace("index", str(index))
            sensor_name = self.get_text(self._name_oid, str(index))
            self._attr_name = (
                f"{device_name} {self._name_prefix} {sensor_name} {self._name_suffix}"
            )
        elif not self.has_entity_name:
            self._attr_name = f"{device_name} {self._name_prefix} {self._name_suffix}"

        self._value_oid = self._value_oid.replace("index", str(index))
        self._attr_unique_id = f"{DOMAIN}_{self.identifier}_{self._value_oid}"

    def get_data(self, oid: str, default=None):
        """Fetch data from the coordinator, using the fallback for missing values."""
        value = self.coordinator.data.get(oid)
        return default if value in (None, "") else value

    def get_environment_value(self) -> int | float | bool | None:
        """Return the latest reading or unknown after a probe disappears."""
        reading = self.coordinator.data.get("environment", {}).get(self._value_oid)
        return reading.value if reading is not None else None

    def get_text(self, oid: str, default: str | None = None) -> str | None:
        """Fetch data as text, because SNMP values can be cast to numbers."""
        value = self.get_data(oid, default)
        return None if value is None else str(value)

    @property
    def identifier(self) -> str:
        """Share a stable identifier across all entities and refreshes."""
        return self.coordinator.device_identifier

    @property
    def device_name(self) -> str:
        """Resolve the display name independently of the DeviceInfo representation."""
        return (
            self.get_text(SNMP_OID_IDENT_SYSTEM_NAME)
            or self.get_text(SNMP_OID_IDENT_PRODUCT_NAME)
            or self.get_text(SNMP_OID_IDENT_PRODUCT_NAME_XUPS)
            or self.get_text(SNMP_OID_IDENT_SERIAL_NUMBER_XUPS)  # upsIdentName
            or self.coordinator.config_entry.title
        )

    @property
    def device_info(self) -> DeviceInfo:
        """Return the device registry metadata."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.identifier)},
            manufacturer=MANUFACTURER,
            model=(
                self.get_text(SNMP_OID_IDENT_PART_NUMBER)
                or self.get_text(SNMP_OID_IDENT_PRODUCT_NAME)
                or self.get_text(SNMP_OID_IDENT_PRODUCT_NAME_XUPS)
            ),
            name=self.device_name,
            serial_number=self.get_text(SNMP_OID_IDENT_SERIAL_NUMBER),
            sw_version=self.get_text(
                SNMP_OID_IDENT_FIRMWARE_VERSION,
                self.get_text(SNMP_OID_IDENT_FIRMWARE_VERSION_XUPS),
            ),
        )

    @property
    def extra_state_attributes(self):
        """Return the state attributes."""
        return {ATTR_BATTERY_LEVEL: self.get_data(SNMP_OID_BATTERY_CAPACITY)}
