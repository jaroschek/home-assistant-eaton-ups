"""Test battery warnings and recovery on confirmed XUPS flag values."""

from unittest.mock import patch

import pytest

from custom_components.eaton_ups import binary_sensor, const
from custom_components.eaton_ups.coordinator import SnmpCoordinator


@pytest.mark.parametrize(
    "value", [None, "", 0, -1, 3, 99, True, False, 1.0, 2.0, "2", "invalid"]
)
async def test_invalid_battery_flag(
    coordinator: SnmpCoordinator, value: object
) -> None:
    """An invalid first reading must neither raise nor dismiss a notification."""
    coordinator.data[const.SNMP_OID_BATTERY_FAILURE] = value
    with (
        patch.object(binary_sensor.persistent_notification, "create") as create,
        patch.object(binary_sensor.persistent_notification, "dismiss") as dismiss,
    ):
        sensor = binary_sensor.SnmpBatteryFailureSensorEntity(coordinator)
        assert sensor.is_on is None
        create.assert_not_called()
        dismiss.assert_not_called()


async def test_confirmed_clear_on_setup(coordinator: SnmpCoordinator) -> None:
    """Clear a lingering battery failure notification on the first no(2)."""
    coordinator.data[const.SNMP_OID_BATTERY_FAILURE] = 2
    with (
        patch.object(binary_sensor.persistent_notification, "create") as create,
        patch.object(binary_sensor.persistent_notification, "dismiss") as dismiss,
    ):
        sensor = binary_sensor.SnmpBatteryFailureSensorEntity(coordinator)
        assert sensor.is_on is False
        create.assert_not_called()
        dismiss.assert_called_once_with(coordinator.hass, sensor.unique_id)


@pytest.mark.parametrize(
    ("entity_type", "oid"),
    [
        (binary_sensor.SnmpBatteryFailureSensorEntity, const.SNMP_OID_BATTERY_FAILURE),
        (
            binary_sensor.SnmpBatteryNotPresentSensorEntity,
            const.SNMP_OID_BATTERY_NOT_PRESENT,
        ),
        (binary_sensor.SnmpBatteryAgedSensorEntity, const.SNMP_OID_BATTERY_AGED),
        (
            binary_sensor.SnmpBatteryLowCapacitySensorEntity,
            const.SNMP_OID_BATTERY_LOW_CAPACITY,
        ),
    ],
)
async def test_battery_warning_lifecycle(
    coordinator: SnmpCoordinator,
    entity_type: type[binary_sensor.SnmpBatteryBinarySensorEntity],
    oid: str,
) -> None:
    """Only an explicit no(2) clears the warning, even after a gap in reporting."""
    coordinator.data[oid] = 1
    with (
        patch.object(binary_sensor.persistent_notification, "create") as create,
        patch.object(binary_sensor.persistent_notification, "dismiss") as dismiss,
        patch("homeassistant.helpers.entity.Entity.async_write_ha_state"),
    ):
        sensor = entity_type(coordinator)
        assert sensor.is_on is True
        assert create.call_args.kwargs["notification_id"] == sensor.unique_id

        # A passed self-test and an empty alarm table cannot clear a separate flag.
        coordinator.data[const.SNMP_OID_BATTERY_TEST_STATUS] = 2
        coordinator.data[const.SNMP_OID_ALARMS_PRESENT_XUPS] = 0
        coordinator.data.pop(oid)
        sensor._handle_coordinator_update()
        assert sensor.is_on is None
        for value in (0, 99, "invalid"):
            coordinator.data[oid] = value
            sensor._handle_coordinator_update()
            assert sensor.is_on is None

        coordinator.data[oid] = 1
        sensor._handle_coordinator_update()
        assert sensor.is_on is True
        create.assert_called_once()
        dismiss.assert_not_called()

        coordinator.data[oid] = 2
        sensor._handle_coordinator_update()
        sensor._handle_coordinator_update()
        assert sensor.is_on is False
        dismiss.assert_called_once_with(coordinator.hass, sensor.unique_id)
