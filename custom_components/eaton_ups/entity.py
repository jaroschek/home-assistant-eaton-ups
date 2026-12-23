"""Definition of base Eaton UPS Entity."""

from __future__ import annotations

from homeassistant.const import ATTR_BATTERY_LEVEL
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    DOMAIN,
    MANUFACTURER,
    SNMP_OID_ALARM_DESCR,
    SNMP_OID_ALARM_DESCR_XUPS,
    SNMP_OID_ALARMS_PRESENT,
    SNMP_OID_ALARMS_PRESENT_XUPS,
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


def active_alarm_oids(data: dict) -> list[str] | None:
    """Return the alarm OIDs of all active alarm rows, without repeats.

    Both alarm tables are read and merged, as a device may fill either or both.
    Returns None when the alarm state is unknown: no table reports a count, or a
    table reports more alarms than rows were read (a partial read must never
    look like "no alarm").
    """
    alarm_oids: list[str] = []
    reported = False
    for count_oid, descr_oid in (
        (SNMP_OID_ALARMS_PRESENT, SNMP_OID_ALARM_DESCR),
        (SNMP_OID_ALARMS_PRESENT_XUPS, SNMP_OID_ALARM_DESCR_XUPS),
    ):
        count = data.get(count_oid)
        if not isinstance(count, int):
            continue
        reported = True
        prefix = descr_oid.replace("index", "")
        # Row order follows the OID index, not string order, so sort numerically.
        rows = sorted(
            (oid for oid in data if oid.startswith(prefix)),
            key=lambda oid: int(oid[len(prefix) :]),
        )
        if len(rows) < count:
            return None
        for oid in rows:
            alarm_oid = str(data[oid]).lstrip(".")
            if alarm_oid not in alarm_oids:
                alarm_oids.append(alarm_oid)
    return alarm_oids if reported else None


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
        else:
            self._attr_name = f"{device_name} {self._name_prefix} {self._name_suffix}"

        self._value_oid = self._value_oid.replace("index", str(index))
        self._attr_unique_id = f"{DOMAIN}_{self.identifier}_{self._value_oid}"

    def get_data(self, oid: str, default=None):
        """Fetch data from the coordinator, using the fallback for missing values."""
        value = self.coordinator.data.get(oid)
        return default if value in (None, "") else value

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
            model=self.get_text(SNMP_OID_IDENT_PART_NUMBER),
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
