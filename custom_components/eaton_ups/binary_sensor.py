"""Support for Eaton UPS binary sensors."""

from __future__ import annotations

from homeassistant.components import persistent_notification
from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.translation import async_get_cached_translations

from .alarms import decode_alarms
from .const import (
    DOMAIN,
    SNMP_OID_ALARMS_PRESENT,
    SNMP_OID_BATTERY_AGED,
    SNMP_OID_BATTERY_FAILURE,
    SNMP_OID_BATTERY_LOW_CAPACITY,
    SNMP_OID_BATTERY_NOT_PRESENT,
)
from .coordinator import SnmpCoordinator
from .entity import SnmpEntity, async_discover_environment
from .environment import EnvironmentalReading

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the sensors."""

    coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = [
        SnmpBatteryFailureSensorEntity(coordinator),
        SnmpBatteryNotPresentSensorEntity(coordinator),
        SnmpBatteryAgedSensorEntity(coordinator),
        SnmpBatteryLowCapacitySensorEntity(coordinator),
        SnmpAlarmActiveSensorEntity(coordinator),
    ]

    async_add_entities(entities)
    async_discover_environment(
        entry, async_add_entities, SnmpEnvironmentInputEntity, binary=True
    )


class SnmpEnvironmentInputEntity(SnmpEntity, BinarySensorEntity):
    """Represent a dry contact or a digital input without raising UPS alerts."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: SnmpCoordinator, oid: str, reading: EnvironmentalReading
    ) -> None:
        """Set up a contact using the probe and input indices."""
        self._value_oid = oid
        self._attr_translation_key = reading.key
        self._attr_translation_placeholders = {"index": reading.index}
        if reading.key == "emp_contact":
            self._attr_device_class = BinarySensorDeviceClass.OPENING
        super().__init__(coordinator)

    @property
    def is_on(self) -> bool | None:
        """Report open for legacy contacts and active for polarity-aware inputs."""
        value = self.get_environment_value()
        return value if isinstance(value, bool) else None


class SnmpBinarySensorEntity(SnmpEntity, BinarySensorEntity):
    """Notify on confirmed changes to an Eaton UPS problem."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _last_alert: tuple[str, ...] | None = None

    def __init__(self, coordinator: SnmpCoordinator, index: str = "") -> None:
        """Initialize an Eaton UPS sensor."""
        super().__init__(coordinator, index)
        self.update_alert()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self.update_alert()
        super().async_write_ha_state()

    def _read_problem(self) -> bool | None:
        """Only explicit XUPS yes(1) and no(2) flags confirm the battery state."""
        value = self.get_data(self._value_oid)
        if type(value) is not int or value not in (1, 2):
            return None
        return value == 1

    def _alert_text(self) -> tuple[str, str]:
        """Return the title and message for a battery problem."""
        return self._attr_name, (
            f"{self._name_prefix} {self._name_suffix} detected for {self.device_name}"
        )

    def update_alert(self) -> None:
        """Keep a notification through unknown readings and update it only on change."""
        self._attr_is_on = self._read_problem()
        if self.is_on is None:
            return
        alert = self._alert_text() if self.is_on else ()
        if alert == self._last_alert:
            return
        if alert:
            title, message = alert
            persistent_notification.create(
                self.coordinator.hass,
                message,
                title=title,
                notification_id=self._attr_unique_id,
            )
        else:
            persistent_notification.dismiss(self.coordinator.hass, self._attr_unique_id)
        self._last_alert = alert


class SnmpBatteryBinarySensorEntity(SnmpBinarySensorEntity):
    """Representation of a Eaton UPS battery binary sensor."""

    _name_prefix = "Battery"


class SnmpBatteryFailureSensorEntity(SnmpBatteryBinarySensorEntity):
    """Representation of a Eaton UPS battery failure sensor."""

    _name_suffix = "Failure"
    _value_oid = SNMP_OID_BATTERY_FAILURE


class SnmpBatteryNotPresentSensorEntity(SnmpBatteryBinarySensorEntity):
    """Representation of a Eaton UPS battery not present sensor."""

    _name_suffix = "Not Present"
    _value_oid = SNMP_OID_BATTERY_NOT_PRESENT


class SnmpBatteryAgedSensorEntity(SnmpBatteryBinarySensorEntity):
    """Representation of a Eaton UPS battery aged sensor."""

    _name_suffix = "Aged"
    _value_oid = SNMP_OID_BATTERY_AGED


class SnmpBatteryLowCapacitySensorEntity(SnmpBatteryBinarySensorEntity):
    """Representation of a Eaton UPS battery low capacity sensor."""

    _attr_device_class = BinarySensorDeviceClass.BATTERY

    _name_suffix = "Low Capacity"
    _value_oid = SNMP_OID_BATTERY_LOW_CAPACITY


class SnmpAlarmActiveSensorEntity(SnmpBinarySensorEntity):
    """Report confirmed faults from either alarm table."""

    _attr_has_entity_name = True
    _attr_translation_key = "alarm_active"
    _value_oid = SNMP_OID_ALARMS_PRESENT
    _faults: frozenset[str] = frozenset()

    def _read_problem(self) -> bool | None:
        """A partial read can confirm new faults but cannot clear existing ones."""
        summary = decode_alarms(self.coordinator.data)
        faults = summary.faults
        if summary.complete:
            self._faults = faults
        elif faults:
            self._faults |= faults
        else:
            return None
        return bool(self._faults)

    def _alert_text(self) -> tuple[str, str]:
        """List the actual faults in Home Assistant's configured language."""
        hass = self.coordinator.hass
        labels = async_get_cached_translations(
            hass, hass.config.language, "entity", DOMAIN
        )
        root = f"component.{DOMAIN}.entity"
        title = labels.get(f"{root}.binary_sensor.alarm_active.name", "Alarm active")
        prefix = f"{root}.sensor.active_alarms.state_attributes.alarms.state."
        details = [
            labels.get(prefix + key, key.replace("_", " ").capitalize())
            for key in sorted(self._faults)
        ]
        return f"{self.device_name} – {title}", "\n".join(
            f"- {item}" for item in details
        )
