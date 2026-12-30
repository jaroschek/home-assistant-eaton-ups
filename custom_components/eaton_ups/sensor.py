"""Support for Eaton UPS sensors."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util.dt import get_time_zone

from .alarms import decode_alarms
from .const import (
    ATTR_SNMP_VALUE,
    SNMP_OID_ALARMS_PRESENT_XUPS,
    SNMP_OID_AMBIENT_TEMPERATURE,
    SNMP_OID_BATTERY_ABM_STATUS,
    SNMP_OID_BATTERY_CAPACITY,
    SNMP_OID_BATTERY_CURRENT,
    SNMP_OID_BATTERY_LAST_REPLACED,
    SNMP_OID_BATTERY_REMAINING,
    SNMP_OID_BATTERY_TEST_STATUS,
    SNMP_OID_BATTERY_VOLTAGE,
    SNMP_OID_CONFIG_LOW_BATTERY_TIME,
    SNMP_OID_INPUT_CURRENT,
    SNMP_OID_INPUT_FREQUENCY,
    SNMP_OID_INPUT_FREQUENCY_RFC1628,
    SNMP_OID_INPUT_NAME,
    SNMP_OID_INPUT_NUM_PHASES,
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
    SNMP_OID_OUTPUT_SOURCE,
    SNMP_OID_OUTPUT_STATUS,
    SNMP_OID_OUTPUT_VOLTAGE,
    SNMP_OID_OUTPUT_WATTS,
    AbmStatus,
    BatteryTestStatus,
    InputSource,
    InputStatus,
    OutputSource,
    OutputStatus,
)
from .coordinator import SnmpCoordinator
from .entity import SnmpEntity, async_discover_environment
from .environment import EnvironmentalReading

PARALLEL_UPDATES = 0


def _ambient_temperature(coordinator: SnmpCoordinator) -> int | None:
    """Validate xupsEnvAmbientTemp in whole degrees Celsius."""
    value = coordinator.data.get(SNMP_OID_AMBIENT_TEMPERATURE)
    return value if type(value) is int and -100 <= value <= 200 else None


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the sensors."""

    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        SnmpBatteryVoltageSensorEntity(coordinator),
        # SnmpBatteryCurrentSensorEntity(coordinator),
        SnmpBatteryCapacitySensorEntity(coordinator),
        SnmpBatteryAbmStatusSensorEntity(coordinator),
        SnmpBatteryLastReplacedSensorEntity(coordinator),
        SnmpBatteryRemainingSensorEntity(coordinator),
        SnmpBatteryTestStatusSensorEntity(coordinator),
        SnmpInputFrequencySensorEntity(coordinator),
        SnmpInputSourceSensorEntity(coordinator),
        SnmpInputStatusSensorEntity(coordinator),
        SnmpOutputSourceSensorEntity(coordinator),
        SnmpOutputCumulativeEnergySensorEntity(coordinator),
        SnmpOutputStatusSensorEntity(coordinator),
        SnmpActiveAlarmsSensorEntity(coordinator),
        SnmpConfigLowBatteryTimeSensorEntity(coordinator),
    ]

    if _ambient_temperature(coordinator) is not None:
        entities.append(SnmpAmbientTemperatureSensorEntity(coordinator))
    else:
        # A card may first report its temperature after the initial refresh.
        @callback
        def _discover_temperature() -> None:
            nonlocal unsubscribe
            if unsubscribe is None or _ambient_temperature(coordinator) is None:
                return
            unsubscribe()
            unsubscribe = None
            async_add_entities([SnmpAmbientTemperatureSensorEntity(coordinator)])

        unsubscribe: CALLBACK_TYPE | None = coordinator.async_add_listener(
            _discover_temperature
        )
        entry.async_on_unload(lambda: unsubscribe() if unsubscribe else None)

    for index in range(
        1,
        coordinator.data.get(SNMP_OID_INPUT_NUM_PHASES, 0) + 1,
    ):
        entities.append(SnmpInputVoltageSensorEntity(coordinator, index))
        # entities.append(SnmpInputCurrentSensorEntity(coordinator, index))
        # entities.append(SnmpInputWattsSensorEntity(coordinator, index))

    for index in range(
        1,
        coordinator.data.get(SNMP_OID_OUTPUT_NUM_PHASES, 0) + 1,
    ):
        entities.append(SnmpOutputVoltageSensorEntity(coordinator, index))
        entities.append(SnmpOutputCurrentSensorEntity(coordinator, index))
        entities.append(SnmpOutputWattsSensorEntity(coordinator, index))
        entities.append(SnmpOutputLoadSensorEntity(coordinator, index))

    async_add_entities(entities)
    async_discover_environment(
        entry, async_add_entities, SnmpEnvironmentSensorEntity, binary=False
    )


class SnmpSensorEntity(SnmpEntity, SensorEntity):
    """Representation of a Eaton UPS sensor."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    _multiplier: float | None = None
    _options_enum: type[Enum] | None = None
    _snmp_value: int | None = None

    def __init__(self, coordinator: SnmpCoordinator, index: str = "") -> None:
        """Initialize a Eaton UPS sensor."""
        super().__init__(coordinator, index)
        if self._options_enum is not None:
            self._attr_options = [member.name for member in self._options_enum]
        self._attr_native_value = self._read_value()

    @property
    def extra_state_attributes(self) -> dict[str, int | float | str | None]:
        """Include the original SNMP code alongside the translated enum state."""
        attributes = super().extra_state_attributes
        if self._options_enum is not None:
            attributes[ATTR_SNMP_VALUE] = self._snmp_value
        return attributes

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._attr_native_value = self._read_value()
        super().async_write_ha_state()

    def _read_value(self) -> int | float | str | None:
        """Read this sensor's value, treating missing readings as unknown."""
        value = self.coordinator.data.get(self._value_oid)
        if self._options_enum is not None:
            self._snmp_value = value if type(value) is int else None
            if self._snmp_value is None:
                return None
            try:
                return self._options_enum(self._snmp_value).name
            except ValueError:
                # Preserve unrecognized codes for diagnostics without inventing a state.
                return None
        if value in (None, ""):
            return None
        if self._multiplier is not None:
            value *= self._multiplier
        return value


class SnmpBatterySensorEntity(SnmpSensorEntity):
    """Representation of a Eaton UPS battery sensor."""

    _name_prefix = "Battery"


class SnmpBatteryVoltageSensorEntity(SnmpBatterySensorEntity):
    """Representation of a Eaton UPS battery voltage sensor."""

    _attr_device_class = SensorDeviceClass.VOLTAGE
    _attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT

    _name_suffix = "Voltage"
    _value_oid = SNMP_OID_BATTERY_VOLTAGE


class SnmpBatteryCurrentSensorEntity(SnmpBatterySensorEntity):
    """Representation of a Eaton UPS battery current sensor."""

    _attr_device_class = SensorDeviceClass.CURRENT
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE

    _name_suffix = "Current"
    _value_oid = SNMP_OID_BATTERY_CURRENT


class SnmpBatteryCapacitySensorEntity(SnmpBatterySensorEntity):
    """Representation of a Eaton UPS battery watts sensor."""

    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_native_unit_of_measurement = PERCENTAGE

    _name_suffix = "Capacity"
    _value_oid = SNMP_OID_BATTERY_CAPACITY


class SnmpBatteryAbmStatusSensorEntity(SnmpBatterySensorEntity):
    """Representation of a Eaton UPS battery abm status sensor."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_state_class = None
    _attr_translation_key = "abm_status"
    _options_enum = AbmStatus

    _name_suffix = "ABM Status"
    _value_oid = SNMP_OID_BATTERY_ABM_STATUS


class SnmpBatteryLastReplacedSensorEntity(SnmpBatterySensorEntity):
    """Representation of a Eaton UPS battery last replaced sensor."""

    _attr_device_class = SensorDeviceClass.DATE
    _attr_state_class = None

    _name_suffix = "Last Replaced"
    _value_oid = SNMP_OID_BATTERY_LAST_REPLACED

    @property
    def native_value(self) -> date | None:
        """Return the value reported by the sensor."""
        try:
            return (
                datetime.strptime(self._attr_native_value, "%m/%d/%Y")
                .replace(tzinfo=get_time_zone(self.coordinator.hass.config.time_zone))
                .date()
            )
        except ValueError, TypeError:
            return None


class SnmpBatteryRemainingSensorEntity(SnmpBatterySensorEntity):
    """Representation of a Eaton UPS battery last replaced sensor."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS

    _name_suffix = "Remaining"
    _value_oid = SNMP_OID_BATTERY_REMAINING


class SnmpBatteryTestStatusSensorEntity(SnmpBatterySensorEntity):
    """Representation of a Eaton UPS battery test status sensor."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = None
    _attr_translation_key = "battery_test_status"
    _options_enum = BatteryTestStatus

    _name_suffix = "Test Status"
    _value_oid = SNMP_OID_BATTERY_TEST_STATUS


class SnmpInputSensorEntity(SnmpSensorEntity):
    """Representation of a Eaton UPS input sensor."""

    _name_oid = SNMP_OID_INPUT_NAME
    _name_prefix = "Input"


class SnmpInputFrequencySensorEntity(SnmpInputSensorEntity):
    """Report one utility frequency for the UPS, independent of phase discovery."""

    _attr_device_class = SensorDeviceClass.FREQUENCY
    _attr_native_unit_of_measurement = UnitOfFrequency.HERTZ
    _attr_suggested_display_precision = 1

    _name_prefix = "Utility"
    _name_suffix = "Frequency"
    _value_oid = SNMP_OID_INPUT_FREQUENCY

    def _read_value(self) -> float | None:
        """Prefer the Eaton scalar and fall back to the standard input line."""
        for oid in (self._value_oid, SNMP_OID_INPUT_FREQUENCY_RFC1628):
            value = self.get_data(oid)
            if isinstance(value, (int, float)) and value >= 0:
                return value / 10
        return None


class SnmpInputVoltageSensorEntity(SnmpInputSensorEntity):
    """Representation of a Eaton UPS input voltage sensor."""

    _attr_device_class = SensorDeviceClass.VOLTAGE
    _attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT
    _attr_entity_registry_visible_default = False

    _name_suffix = "Voltage"
    _value_oid = SNMP_OID_INPUT_VOLTAGE


class SnmpInputCurrentSensorEntity(SnmpInputSensorEntity):
    """Representation of a Eaton UPS input current sensor."""

    _attr_device_class = SensorDeviceClass.CURRENT
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
    _attr_entity_registry_visible_default = False

    _name_suffix = "Current"
    _value_oid = SNMP_OID_INPUT_CURRENT


class SnmpInputWattsSensorEntity(SnmpInputSensorEntity):
    """Representation of a Eaton UPS input watts sensor."""

    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT

    _name_suffix = "Watts"
    _value_oid = SNMP_OID_INPUT_WATTS


class SnmpInputSourceSensorEntity(SnmpInputSensorEntity):
    """Representation of a Eaton UPS input source sensor."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_state_class = None
    _attr_translation_key = "input_source"
    _options_enum = InputSource

    _name_suffix = "Source"
    _value_oid = SNMP_OID_INPUT_SOURCE


class SnmpInputStatusSensorEntity(SnmpInputSensorEntity):
    """Representation of a Eaton UPS input status sensor."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_state_class = None
    _attr_translation_key = "input_status"
    _options_enum = InputStatus

    _name_suffix = "Status"
    _value_oid = SNMP_OID_INPUT_STATUS


class SnmpOutputSensorEntity(SnmpSensorEntity):
    """Representation of a Eaton UPS output sensor."""

    _name_oid = SNMP_OID_OUTPUT_NAME
    _name_prefix = "Output"


class SnmpOutputVoltageSensorEntity(SnmpOutputSensorEntity):
    """Representation of a Eaton UPS output voltage sensor."""

    _attr_device_class = SensorDeviceClass.VOLTAGE
    _attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT
    _attr_entity_registry_visible_default = False

    _name_suffix = "Voltage"
    _value_oid = SNMP_OID_OUTPUT_VOLTAGE


class SnmpOutputCurrentSensorEntity(SnmpOutputSensorEntity):
    """Representation of a Eaton UPS output current sensor."""

    _attr_device_class = SensorDeviceClass.CURRENT
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
    _attr_entity_registry_visible_default = False

    _name_suffix = "Current"
    _value_oid = SNMP_OID_OUTPUT_CURRENT


class SnmpOutputWattsSensorEntity(SnmpOutputSensorEntity):
    """Representation of a Eaton UPS output watts sensor."""

    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT

    _name_suffix = "Watts"
    _value_oid = SNMP_OID_OUTPUT_WATTS


class SnmpOutputLoadSensorEntity(SnmpOutputSensorEntity):
    """Report each output's load and retain its original entity identifier."""

    _attr_native_unit_of_measurement = PERCENTAGE

    _name_suffix = "Load"
    _value_oid = SNMP_OID_OUTPUT_LOAD

    def _read_value(self) -> int | None:
        """Use the total only for output 1 of a confirmed single-phase UPS."""
        value = self.get_data(self._value_oid)
        if (
            value is None
            and self._value_oid == SNMP_OID_OUTPUT_LOAD.replace("index", "1")
            and self.get_data(SNMP_OID_OUTPUT_NUM_PHASES) == 1
        ):
            value = self.get_data(SNMP_OID_OUTPUT_LOAD_TOTAL)
        return value if type(value) is int and 0 <= value <= 200 else None


class SnmpOutputSourceSensorEntity(SnmpOutputSensorEntity):
    """Representation of a Eaton UPS output source sensor."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_state_class = None
    _attr_translation_key = "output_source"
    _options_enum = OutputSource

    _name_suffix = "Source"
    _value_oid = SNMP_OID_OUTPUT_SOURCE


class SnmpOutputCumulativeEnergySensorEntity(SnmpOutputSensorEntity):
    """Representation of a Eaton UPS output cumulative energy sensor."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.WATT_HOUR
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    _name_suffix = "Energy"
    _value_oid = SNMP_OID_OUTPUT_CUMULATIVE_ENERGY


class SnmpOutputStatusSensorEntity(SnmpOutputSensorEntity):
    """Representation of a Eaton UPS output status sensor."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_state_class = None
    _attr_translation_key = "output_status"
    _options_enum = OutputStatus

    _name_suffix = "Status"
    _value_oid = SNMP_OID_OUTPUT_STATUS


class SnmpEnvironmentSensorEntity(SnmpSensorEntity):
    """A temperature or relative humidity reading from a supported sensor."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: SnmpCoordinator, oid: str, reading: EnvironmentalReading
    ) -> None:
        """Use the measurement OID as a stable channel identifier."""
        self._value_oid = oid
        self._attr_translation_key = reading.key
        if reading.index:
            self._attr_translation_placeholders = {"index": reading.index}
        if reading.key.endswith("humidity"):
            self._attr_device_class = SensorDeviceClass.HUMIDITY
            self._attr_native_unit_of_measurement = PERCENTAGE
        else:
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
        super().__init__(coordinator)

    def _read_value(self) -> int | float | None:
        """Keep the entity through missing or invalid readings."""
        return self.get_environment_value()


class SnmpAmbientTemperatureSensorEntity(SnmpSensorEntity):
    """Report the ambient temperature near the UPS or its network card."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_has_entity_name = True
    _attr_translation_key = "ambient_temperature"
    _value_oid = SNMP_OID_AMBIENT_TEMPERATURE

    def _read_value(self) -> int | None:
        """Return unknown during gaps after discovery."""
        return _ambient_temperature(self.coordinator)


class SnmpActiveAlarmsSensorEntity(SnmpSensorEntity):
    """Count distinct alarm conditions, including informational entries."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True
    _attr_translation_key = "active_alarms"
    # Keep one identity even if the device only supports the standard table.
    _value_oid = SNMP_OID_ALARMS_PRESENT_XUPS

    def _read_value(self) -> int | None:
        """Publish a total only when every expected row was read."""
        self._summary = decode_alarms(self.coordinator.data)
        return len(self._summary.alarms) if self._summary.complete else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose stable keys and the original OIDs, including confirmed partial rows."""
        summary = self._summary
        known = summary.complete or bool(summary.oids)
        return {
            **super().extra_state_attributes,
            "alarms": list(summary.alarms) if known else None,
            "alarm_oids": list(summary.oids) if known else None,
        }


class SnmpConfigLowBatteryTimeSensorEntity(SnmpSensorEntity):
    """Report the configured low-battery threshold in minutes."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_state_class = None
    _attr_translation_key = "low_battery_time"
    _value_oid = SNMP_OID_CONFIG_LOW_BATTERY_TIME

    def _read_value(self) -> int | None:
        """An unsupported setting must not look like a zero-minute threshold."""
        value = self.coordinator.data.get(self._value_oid)
        return value if type(value) is int and value >= 0 else None
