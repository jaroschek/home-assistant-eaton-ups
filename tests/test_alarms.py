"""Tests for the alarm sensors, alarm decoding and alarm table polling."""

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from pysnmp.error import PySnmpError
from pysnmp.proto.rfc1902 import Gauge32, Integer, ObjectIdentifier, ObjectName
from pysnmp.proto.rfc1905 import EndOfMibView, NoSuchInstance, NoSuchObject

from custom_components.eaton_ups import api as api_module
from custom_components.eaton_ups import binary_sensor, const
from custom_components.eaton_ups.alarms import MAX_ALARM_ROWS, decode_alarms
from custom_components.eaton_ups.api import SnmpApi
from custom_components.eaton_ups.binary_sensor import SnmpAlarmActiveSensorEntity
from custom_components.eaton_ups.const import (
    ALARM_NAMES,
    SNMP_OID_ALARM_DESCR,
    SNMP_OID_ALARM_DESCR_XUPS,
    SNMP_OID_ALARMS_PRESENT,
    SNMP_OID_ALARMS_PRESENT_XUPS,
    SNMP_OID_BATTERY_CAPACITY,
    SNMP_OID_CONFIG_LOW_BATTERY_TIME,
)
from custom_components.eaton_ups.coordinator import SnmpCoordinator
from custom_components.eaton_ups.sensor import (
    SnmpActiveAlarmsSensorEntity,
    SnmpBatteryCapacitySensorEntity,
    SnmpConfigLowBatteryTimeSensorEntity,
)

STD_ROW = SNMP_OID_ALARM_DESCR.replace("index", "")
XUPS_ROW = SNMP_OID_ALARM_DESCR_XUPS.replace("index", "")
STD_ALARM = "1.3.6.1.2.1.33.1.6.3."
XUPS_ALARM = "1.3.6.1.4.1.534.1.7."


def test_decode_known_and_unknown_alarms() -> None:
    """Known alarm OIDs get names; unknown ones keep their raw OID."""
    data = {
        SNMP_OID_ALARMS_PRESENT: 1,
        SNMP_OID_ALARMS_PRESENT_XUPS: 3,
        f"{STD_ROW}1": "1.3.6.1.2.1.33.1.6.3.3",
        f"{XUPS_ROW}10": "1.3.6.1.4.1.534.1.7.17",
        f"{XUPS_ROW}2": ".1.3.6.1.4.1.534.1.7.6",
        f"{XUPS_ROW}3": "1.3.6.1.4.1.534.1.7.999",
    }
    assert decode_alarms(data).alarms == (
        "low_battery",
        "return_from_low_battery",
        "1.3.6.1.4.1.534.1.7.999",
        "on_inverter",
    )


@pytest.mark.parametrize(
    ("standard", "eaton", "key"),
    [
        (2, 3, "on_battery"),
        (5, 31, "temperature_bad"),
        (7, 42, "output_bad"),
        (13, 32, "charger_failed"),
        (14, 13, "output_off"),
        (16, 33, "fan_failure"),
        (17, 34, "fuse_failure"),
        (21, 43, "awaiting_power"),
        (22, 27, "shutdown_pending"),
    ],
)
def test_decode_deduplicates_across_tables(standard: int, eaton: int, key: str) -> None:
    """Keep both raw OIDs but count equivalent conditions only once."""
    std_oid, xups_oid = f"{STD_ALARM}{standard}", f"{XUPS_ALARM}{eaton}"
    data = {
        SNMP_OID_ALARMS_PRESENT: 1,
        SNMP_OID_ALARMS_PRESENT_XUPS: 1,
        f"{STD_ROW}9": std_oid,
        f"{XUPS_ROW}3": xups_oid,
    }
    summary = decode_alarms(data)
    assert summary.complete
    assert summary.alarms == (key,)
    assert summary.oids == (std_oid, xups_oid)


@pytest.mark.parametrize("number", [5, 6, 17, 21, 22, 24, 28, 59, 60, 61])
def test_information_is_visible_without_an_alert(number: int) -> None:
    """Normal operation and recovery events are not problems."""
    oid = f"{XUPS_ALARM}{number}"
    summary = decode_alarms({SNMP_OID_ALARMS_PRESENT_XUPS: 1, f"{XUPS_ROW}2": oid})
    assert summary.alarms == (ALARM_NAMES[oid],)
    assert not summary.faults


@pytest.mark.parametrize(
    ("suffix", "value"),
    [
        ("bad", "1.2.3"),
        ("1.2", "1.2.3"),
        ("0", "1.2.3"),
        ("1", ""),
        ("2", None),
        ("3", "bad"),
    ],
)
def test_malformed_row(suffix: str, value: str | None) -> None:
    """A malformed row cannot confirm an alarm or clear a notification."""
    summary = decode_alarms({SNMP_OID_ALARMS_PRESENT: 1, STD_ROW + suffix: value})
    assert not summary.complete
    assert not summary.faults


def test_decode_no_alarms() -> None:
    """An empty table decodes to no alarms."""
    summary = decode_alarms({SNMP_OID_ALARMS_PRESENT: 0})
    assert summary.complete and not summary.alarms


FAULT = "1.3.6.1.4.1.534.1.7.8"
INFO = "1.3.6.1.4.1.534.1.7.17"
RECOVERY = "1.3.6.1.4.1.534.1.7.6"
NEXT_COLUMN = (ObjectName("1.3.6.1.4.1.534.1.7.2.1.3.34"), Integer(0))


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        pytest.param({}, None, id="unsupported"),
        pytest.param({SNMP_OID_ALARMS_PRESENT_XUPS: 1}, None, id="no-rows"),
        pytest.param(
            {SNMP_OID_ALARMS_PRESENT_XUPS: 2, f"{XUPS_ROW}1": FAULT},
            True,
            id="partial-rows-with-confirmed-fault",
        ),
        pytest.param(
            {SNMP_OID_ALARMS_PRESENT_XUPS: 2, f"{XUPS_ROW}1": INFO},
            None,
            id="partial-rows-without-confirmed-fault",
        ),
        pytest.param({SNMP_OID_ALARMS_PRESENT: 0}, False, id="none"),
        pytest.param(
            {
                SNMP_OID_ALARMS_PRESENT_XUPS: 2,
                f"{XUPS_ROW}1": INFO,
                f"{XUPS_ROW}2": "1.3.6.1.4.1.534.1.7.6",
            },
            False,
            id="informational-only",
        ),
        pytest.param(
            {
                SNMP_OID_ALARMS_PRESENT_XUPS: 2,
                f"{XUPS_ROW}1": INFO,
                f"{XUPS_ROW}2": FAULT,
            },
            True,
            id="fault",
        ),
        pytest.param(
            {
                SNMP_OID_ALARMS_PRESENT_XUPS: 1,
                f"{XUPS_ROW}1": ".1.3.6.1.4.1.534.1.7.999",
            },
            True,
            id="unknown-oid",
        ),
        pytest.param(
            {SNMP_OID_ALARMS_PRESENT: 1, f"{STD_ROW}1": "1.3.6.1.2.1.33.1.6.3.24"},
            False,
            id="standard-test-in-progress",
        ),
    ],
)
async def test_alarm_active_binary_sensor(
    coordinator: SnmpCoordinator, data: dict[str, int | str], expected: bool | None
) -> None:
    """Only fault rows turn the sensor on, and no counts leave it unknown."""
    coordinator.data.update(data)
    with (
        patch(
            "custom_components.eaton_ups.binary_sensor.persistent_notification.create"
        ),
        patch(
            "custom_components.eaton_ups.binary_sensor.persistent_notification.dismiss"
        ),
    ):
        assert SnmpAlarmActiveSensorEntity(coordinator).is_on is expected


async def test_alarm_sensors(coordinator: SnmpCoordinator) -> None:
    """The decoded sensor lists every alarm, informational or not."""
    coordinator.data.update(
        {
            SNMP_OID_ALARMS_PRESENT_XUPS: 2,
            f"{XUPS_ROW}34": "1.3.6.1.4.1.534.1.7.6",
            f"{XUPS_ROW}37": "1.3.6.1.4.1.534.1.7.17",
        }
    )
    sensor = SnmpActiveAlarmsSensorEntity(coordinator)
    assert sensor.native_value == 2
    assert sensor.extra_state_attributes["alarms"] == [
        "return_from_low_battery",
        "on_inverter",
    ]
    assert sensor.extra_state_attributes["alarm_oids"] == [
        "1.3.6.1.4.1.534.1.7.6",
        "1.3.6.1.4.1.534.1.7.17",
    ]


@pytest.mark.parametrize("version", ["1", "3"])
async def test_stale_xups_count_clears_after_confirmed_end(
    hass: HomeAssistant, entry: ConfigEntry, version: str
) -> None:
    """A 9PX can report two alarms after only recovery row 34 remains (#88)."""
    api = SnmpApi(MagicMock())
    api._version = version
    api._credentials = api._target = MagicMock()
    coord = SnmpCoordinator(hass, entry, api)
    coord.device_identifier = "ups"
    recovery = (ObjectName(XUPS_ROW + "34"), ObjectIdentifier(RECOVERY))
    fault = (ObjectName(XUPS_ROW + "37"), ObjectIdentifier(FAULT))
    end = (recovery[0], EndOfMibView())
    counts = {SNMP_OID_ALARMS_PRESENT_XUPS: 2}
    if version == "1":
        pages = [[recovery], [fault], [recovery], [NEXT_COLUMN]]
    else:
        pages = [[recovery, fault], [recovery, end]]
    with (
        patch.object(
            api, "get", side_effect=[{}, counts.copy(), {}, {}, counts.copy()]
        ),
        patch.object(
            api_module.hlapi,
            "bulk_cmd",
            AsyncMock(side_effect=[(None, 0, 0, page) for page in pages]),
        ) as bulk,
        patch.object(binary_sensor.persistent_notification, "create") as create,
        patch.object(binary_sensor.persistent_notification, "dismiss") as dismiss,
        patch("homeassistant.helpers.entity.Entity.async_write_ha_state"),
    ):
        await coord.async_refresh()
        active = SnmpAlarmActiveSensorEntity(coord)
        total = SnmpActiveAlarmsSensorEntity(coord)
        assert active.is_on and total.native_value == 2
        create.assert_called_once()
        dismiss.assert_not_called()

        await coord.async_refresh()
        active._handle_coordinator_update()
        total._handle_coordinator_update()
        assert coord.last_update_success
        assert coord.data[SNMP_OID_ALARMS_PRESENT_XUPS] == 2
        assert str(NEXT_COLUMN[0]) not in coord.data
        assert total.native_value == 1
        assert total.extra_state_attributes["alarms"] == ["return_from_low_battery"]
        assert total.extra_state_attributes["alarm_oids"] == [RECOVERY]
        assert active.is_on is False
        dismiss.assert_called_once_with(hass, active.unique_id)
        assert bulk.await_count == len(pages)


@pytest.mark.parametrize(
    "last_page",
    [
        pytest.param(("Timeout", 0, 0, []), id="transport"),
        pytest.param(TimeoutError(), id="timeout"),
        pytest.param(PySnmpError("failed"), id="snmp-exception"),
        pytest.param((None, 2, 1, []), id="v1-no-such-name"),
        pytest.param((None, 6, 1, []), id="no-access"),
        pytest.param((None, 0, 0, []), id="empty-response"),
        *[
            pytest.param(
                (None, 0, 0, [(ObjectName(oid), value), NEXT_COLUMN]), id=reason
            )
            for oid, value, reason in [
                (XUPS_ROW + "35", NoSuchObject(), "no-such-object"),
                (XUPS_ROW + "35", NoSuchInstance(), "no-such-instance"),
                (XUPS_ROW + "34", ObjectIdentifier(INFO), "repeated-index"),
                (XUPS_ROW + "3", ObjectIdentifier(INFO), "decreasing-index"),
                (STD_ROW + "1", ObjectIdentifier(INFO), "earlier-column"),
                (XUPS_ROW + "35.1", ObjectIdentifier(INFO), "invalid-index"),
                (XUPS_ROW + "35", Integer(1), "invalid-alarm"),
            ]
        ],
    ],
)
async def test_incomplete_walk_cannot_clear_notification(
    hass: HomeAssistant, entry: ConfigEntry, last_page: tuple | Exception
) -> None:
    """Keep earlier faults until a later refresh proves that the column ended."""
    api = SnmpApi(MagicMock())
    api._version = "1"
    api._credentials = api._target = MagicMock()
    coord = SnmpCoordinator(hass, entry, api)
    coord.device_identifier = "ups"
    coord.async_set_updated_data(
        {SNMP_OID_ALARMS_PRESENT_XUPS: 1, XUPS_ROW + "37": FAULT}
    )
    recovery = (ObjectName(XUPS_ROW + "34"), ObjectIdentifier(RECOVERY))
    with (
        patch.object(
            api, "get", side_effect=[{}, {SNMP_OID_ALARMS_PRESENT_XUPS: 3}, {}]
        ),
        patch.object(
            api_module.hlapi,
            "bulk_cmd",
            AsyncMock(side_effect=[(None, 0, 0, [recovery]), last_page]),
        ),
        patch.object(binary_sensor.persistent_notification, "create") as create,
        patch.object(binary_sensor.persistent_notification, "dismiss") as dismiss,
        patch("homeassistant.helpers.entity.Entity.async_write_ha_state"),
    ):
        active = SnmpAlarmActiveSensorEntity(coord)
        assert active.is_on is True
        await coord.async_refresh()
        active._handle_coordinator_update()
        assert coord.last_update_success
        assert active.is_on is None
        assert SnmpActiveAlarmsSensorEntity(coord).native_value is None
        assert coord.data[XUPS_ROW + "34"] == RECOVERY
        create.assert_called_once()
        dismiss.assert_not_called()


@pytest.mark.parametrize(
    "end", [NEXT_COLUMN, (ObjectName(XUPS_ROW[:-1]), EndOfMibView())]
)
async def test_positive_count_with_no_visible_rows(
    hass: HomeAssistant, entry: ConfigEntry, end: tuple
) -> None:
    """Skipping a whole column can indicate a restricted view or missing support."""
    api = SnmpApi(MagicMock())
    api._version = "3"
    api._credentials = api._target = MagicMock()
    coord = SnmpCoordinator(hass, entry, api)
    with (
        patch.object(
            api, "get", side_effect=[{}, {SNMP_OID_ALARMS_PRESENT_XUPS: 1}, {}]
        ),
        patch.object(
            api_module.hlapi, "bulk_cmd", AsyncMock(return_value=(None, 0, 0, [end]))
        ),
    ):
        await coord.async_refresh()
    assert coord.last_update_success
    assert not decode_alarms(coord.data).complete


async def test_alarm_table_ends_are_independent_per_poll(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """A complete column must never compensate for an interrupted sibling walk."""
    api = SnmpApi(MagicMock())
    api._version = "3"
    api._credentials = api._target = MagicMock()
    coord = SnmpCoordinator(hass, entry, api)
    coord.device_identifier = "ups"
    counts = {SNMP_OID_ALARMS_PRESENT: 2, SNMP_OID_ALARMS_PRESENT_XUPS: 2}
    std = ObjectName(STD_ROW + "9")
    xups = ObjectName(XUPS_ROW + "34")
    standard = (
        None,
        0,
        0,
        [(std, ObjectIdentifier(STD_ALARM + "2")), (std, EndOfMibView())],
    )
    eaton = (None, 0, 0, [(xups, ObjectIdentifier(XUPS_ALARM + "3")), NEXT_COLUMN])
    recovery = (None, 0, 0, [(xups, ObjectIdentifier(RECOVERY))])
    with (
        patch.object(
            api, "get", side_effect=[{}, counts.copy(), {}, {}, counts.copy()]
        ),
        patch.object(
            api_module.hlapi,
            "bulk_cmd",
            AsyncMock(
                side_effect=[standard, eaton, standard, recovery, ("Timeout", 0, 0, [])]
            ),
        ),
        patch.object(binary_sensor.persistent_notification, "create") as create,
    ):
        await coord.async_refresh()
        previous = coord.data
        summary = decode_alarms(previous)
        assert summary.complete
        assert summary.alarms == ("on_battery",)
        assert len(summary.oids) == 2
        assert SnmpActiveAlarmsSensorEntity(coord).native_value == 1
        assert SnmpAlarmActiveSensorEntity(coord).is_on is True
        create.assert_called_once()

        await coord.async_refresh()
        assert coord.last_update_success
        assert SnmpActiveAlarmsSensorEntity(coord).native_value is None
        assert decode_alarms(coord.data).faults == {"on_battery"}
        assert decode_alarms(previous) == summary


async def test_alarm_tables_read_only_when_present(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Alarm rows are fetched for non-zero counts only."""
    api = MagicMock(spec=SnmpApi)
    api.get.side_effect = [
        {},
        {SNMP_OID_ALARMS_PRESENT: 0, SNMP_OID_ALARMS_PRESENT_XUPS: 1},
        {},  # Environmental discovery
    ]
    api.iter_column.return_value.__aiter__.return_value = [
        (f"{XUPS_ROW}5", "1.3.6.1.4.1.534.1.7.3")
    ]
    coordinator = SnmpCoordinator(hass, entry, api)
    await coordinator.async_refresh()
    api.iter_column.assert_called_once_with(XUPS_ROW, 1, timeout=5)
    assert coordinator.data[f"{XUPS_ROW}5"] == "1.3.6.1.4.1.534.1.7.3"


@pytest.mark.parametrize(
    ("data", "expected", "alarms"),
    [
        pytest.param({}, None, None, id="no-counts"),
        pytest.param({SNMP_OID_ALARMS_PRESENT: 0}, 0, [], id="empty-table"),
        pytest.param({SNMP_OID_ALARMS_PRESENT_XUPS: 1}, None, None, id="no-rows"),
        pytest.param(
            {SNMP_OID_ALARMS_PRESENT_XUPS: 2, f"{XUPS_ROW}1": FAULT},
            None,
            ["internal_failure"],
            id="partial-rows",
        ),
    ],
)
async def test_active_alarms_unknown_states(
    coordinator: SnmpCoordinator,
    data: dict[str, int | str],
    expected: int | None,
    alarms: list[str] | None,
) -> None:
    """Active Alarms is unknown without counts or with incomplete rows."""
    coordinator.data.update(data)
    sensor = SnmpActiveAlarmsSensorEntity(coordinator)
    assert sensor.native_value == expected
    assert sensor.extra_state_attributes["alarms"] == alarms


@pytest.mark.parametrize(
    ("value", "expected"), [(None, None), (0, 0), (7, 7), (-1, None), ("bad", None)]
)
async def test_low_battery_time(
    coordinator: SnmpCoordinator, value: int | str | None, expected: int | None
) -> None:
    """The configured warning threshold is a duration independent of battery runtime."""
    coordinator.data.update(
        {SNMP_OID_CONFIG_LOW_BATTERY_TIME: value, const.SNMP_OID_BATTERY_REMAINING: 600}
    )
    sensor = SnmpConfigLowBatteryTimeSensorEntity(coordinator)
    assert sensor.native_value == expected
    assert sensor.native_unit_of_measurement == UnitOfTime.MINUTES
    assert sensor.state_class is None


@pytest.mark.parametrize("count", [-1, True, 1.5, "invalid", MAX_ALARM_ROWS + 1])
async def test_invalid_alarm_count(
    hass: HomeAssistant, entry: ConfigEntry, count: object
) -> None:
    """An invalid counter cannot start a walk or certify an empty table."""
    api = MagicMock(spec=SnmpApi)
    api.get.side_effect = [
        {SNMP_OID_BATTERY_CAPACITY: 90},
        {SNMP_OID_ALARMS_PRESENT: 0, SNMP_OID_ALARMS_PRESENT_XUPS: count},
        {},  # Environmental discovery
    ]
    coordinator = SnmpCoordinator(hass, entry, api)
    await coordinator.async_refresh()
    api.iter_column.assert_not_called()
    assert coordinator.last_update_success
    assert not decode_alarms(coordinator.data).complete


@pytest.mark.parametrize("scalar_error", [True, False])
@pytest.mark.parametrize("exc", [RuntimeError, PySnmpError, TimeoutError])
async def test_alarm_failure_isolated(
    hass: HomeAssistant, entry: ConfigEntry, scalar_error: bool, exc: type[Exception]
) -> None:
    """Optional read failures keep fresh base values and any confirmed faults."""
    api = MagicMock(spec=SnmpApi)
    api.get.side_effect = [
        {SNMP_OID_BATTERY_CAPACITY: 91},
        exc("Timeout")
        if scalar_error
        else {
            SNMP_OID_ALARMS_PRESENT: 1,
            SNMP_OID_ALARMS_PRESENT_XUPS: 1,
            SNMP_OID_CONFIG_LOW_BATTERY_TIME: 5,
        },
        {},  # Environmental discovery
    ]
    standard = MagicMock()
    standard.__aiter__.return_value = [(STD_ROW + "25", STD_ALARM + "3")]
    api.iter_column.side_effect = [standard, exc("Timeout")]
    coord = SnmpCoordinator(hass, entry, api)
    coord.device_identifier = "ups"
    await coord.async_refresh()
    capacity = SnmpBatteryCapacitySensorEntity(coord)
    assert coord.last_update_success and capacity.available
    assert capacity.native_value == 91
    assert SnmpActiveAlarmsSensorEntity(coord).native_value is None
    with patch.object(binary_sensor.persistent_notification, "create") as create:
        alarm = SnmpAlarmActiveSensorEntity(coord)
        if scalar_error:
            assert alarm.is_on is None
            create.assert_not_called()
        else:
            assert alarm.is_on is True
            assert SnmpConfigLowBatteryTimeSensorEntity(coord).native_value == 5
            create.assert_called_once()


@pytest.mark.parametrize("version", ["1", "3"])
async def test_late_timeout_preserves_confirmed_rows(
    hass: HomeAssistant, entry: ConfigEntry, version: str
) -> None:
    """Keep the first fault even if a subsequent request for the same table fails."""
    api = SnmpApi(MagicMock())
    api._version = version
    api._target = api._credentials = MagicMock()
    coord = SnmpCoordinator(hass, entry, api)
    coord.device_identifier = "ups"
    counts = [(ObjectName(SNMP_OID_ALARMS_PRESENT_XUPS), Gauge32(5))]
    base = [(ObjectName(SNMP_OID_BATTERY_CAPACITY), Integer(94))]
    first = [(ObjectName(XUPS_ROW + "31"), ObjectIdentifier(FAULT))]
    with (
        patch.object(
            api_module.hlapi, "next_cmd", AsyncMock(return_value=(None, 2, 1, []))
        ),
        patch.object(
            api_module.hlapi,
            "get_cmd",
            AsyncMock(
                side_effect=[(None, 0, 0, base), (None, 0, 0, counts), (None, 0, 0, [])]
            ),
        ) as get,
        patch.object(
            api_module.hlapi,
            "bulk_cmd",
            AsyncMock(side_effect=[(None, 0, 0, first), ("Timeout", 0, 0, [])]),
        ) as bulk,
        patch.object(binary_sensor.persistent_notification, "create") as create,
    ):
        await coord.async_refresh()
        assert coord.last_update_success
        assert coord.data[XUPS_ROW + "31"] == FAULT
        assert SnmpAlarmActiveSensorEntity(coord).is_on is True
        create.assert_called_once()
        assert SnmpActiveAlarmsSensorEntity(coord).native_value is None
        assert all(call.kwargs["lookupMib"] is False for call in get.await_args_list)
        assert all(call.kwargs["lookupMib"] is False for call in bulk.await_args_list)
        assert get.await_args_list[0].args[2] is api._target
        assert get.await_args_list[1].args[2].retries == 0
        assert bulk.await_args.args[2].retries == 0


@pytest.mark.parametrize("version", ["1", "3"])
async def test_counter_loss_and_recovery(
    hass: HomeAssistant, entry: ConfigEntry, version: str
) -> None:
    """A missing XUPS counter must not let an empty RFC table clear an alert."""
    api = SnmpApi(MagicMock())
    api._version = version
    api._credentials = api._target = MagicMock()
    coord = SnmpCoordinator(hass, entry, api)
    coord.device_identifier = "ups"
    std = (ObjectName(SNMP_OID_ALARMS_PRESENT), Gauge32(0))
    xups = ObjectName(SNMP_OID_ALARMS_PRESENT_XUPS)
    active = (None, 0, 0, [std, (xups, Gauge32(1))])
    missing = (
        [(None, 2, 2, []), (None, 0, 0, [std])]
        if version == "1"
        else [(None, 0, 0, [std, (xups, NoSuchObject())])]
    )
    clear = (None, 0, 0, [std, (xups, Gauge32(0))])
    base = (None, 0, 0, [(ObjectName(SNMP_OID_BATTERY_CAPACITY), Integer(93))])
    rows = (None, 0, 0, [(ObjectName(XUPS_ROW + "93"), ObjectIdentifier(FAULT))])
    discovery = [(None, 0, 0, [])] if version == "3" else []
    replies = [base, active, *discovery, base, *missing, base, active, base, clear]
    with (
        patch.object(api_module.hlapi, "get_cmd", AsyncMock(side_effect=replies)),
        patch.object(
            api_module.hlapi, "next_cmd", AsyncMock(return_value=(None, 2, 1, []))
        ),
        patch.object(
            api_module.hlapi, "bulk_cmd", AsyncMock(return_value=rows)
        ) as bulk,
        patch.object(binary_sensor.persistent_notification, "create") as create,
        patch.object(binary_sensor.persistent_notification, "dismiss") as dismiss,
        patch("homeassistant.helpers.entity.Entity.async_write_ha_state"),
    ):
        await coord.async_refresh()
        alarm = SnmpAlarmActiveSensorEntity(coord)
        assert alarm.is_on is True
        create.assert_called_once()
        for expected in [None, True, False]:
            await coord.async_refresh()
            alarm._handle_coordinator_update()
            assert coord.last_update_success
            assert alarm.is_on is expected
            if expected is not False:
                dismiss.assert_not_called()
        assert bulk.await_count == 2
        create.assert_called_once()
        dismiss.assert_called_once_with(hass, alarm.unique_id)


async def test_notification_changes_only_for_faults(
    coordinator: SnmpCoordinator,
) -> None:
    """Preserve unresolved problems on incomplete polls, and ignore row order."""
    coordinator.data.update({SNMP_OID_ALARMS_PRESENT_XUPS: 1, XUPS_ROW + "2": FAULT})
    with (
        patch.object(binary_sensor.persistent_notification, "create") as create,
        patch.object(binary_sensor.persistent_notification, "dismiss") as dismiss,
        patch("homeassistant.helpers.entity.Entity.async_write_ha_state"),
    ):
        binary = SnmpAlarmActiveSensorEntity(coordinator)
        assert "Internal failure" in create.call_args.args[1]
        coordinator.data.update(
            {SNMP_OID_ALARMS_PRESENT_XUPS: 2, XUPS_ROW + "10": INFO}
        )
        binary._handle_coordinator_update()
        create.assert_called_once()
        coordinator.data.pop(XUPS_ROW + "2")
        binary._handle_coordinator_update()
        assert binary.is_on is None
        dismiss.assert_not_called()
        coordinator.data.update(
            {SNMP_OID_ALARMS_PRESENT: 1, STD_ROW + "6": STD_ALARM + "16"}
        )
        binary._handle_coordinator_update()
        assert binary.is_on
        assert create.call_count == 2
        message = create.call_args.args[1]
        assert "Fan failure" in message and "Internal failure" in message
        assert "On inverter" not in message
        coordinator.data[SNMP_OID_ALARMS_PRESENT_XUPS] = 1
        binary._handle_coordinator_update()
        assert create.call_count == 3
        assert "Internal failure" not in create.call_args.args[1]
        assert "Fan failure" in create.call_args.args[1]
        coordinator.data.pop(STD_ROW + "6")
        coordinator.data[SNMP_OID_ALARMS_PRESENT] = 0
        binary._handle_coordinator_update()
        assert binary.is_on is False
        binary._handle_coordinator_update()
        dismiss.assert_called_once()


def test_alarm_mapping_and_translations() -> None:
    """Cover both MIBs and the names of all three diagnostics in both languages."""
    assert set(ALARM_NAMES) == {
        *(f"{STD_ALARM}{n}" for n in range(1, 25)),
        *(f"{XUPS_ALARM}{n}" for n in [*range(3, 18), *range(20, 45), *range(51, 63)]),
    }
    assert const.ALARMS_INFORMATIONAL <= set(ALARM_NAMES.values())
    root = Path(const.__file__).parent
    for filename in ("strings.json", "translations/en.json", "translations/de.json"):
        entities = json.loads((root / filename).read_text(encoding="utf-8"))["entity"]
        assert entities["binary_sensor"]["alarm_active"]["name"]
        assert entities["sensor"]["low_battery_time"]["name"]
        sensor = entities["sensor"]["active_alarms"]
        assert sensor["name"] and sensor["state_attributes"]["alarm_oids"]["name"]
        labels = sensor["state_attributes"]["alarms"]["state"]
        assert set(labels) == set(ALARM_NAMES.values())
        assert all(labels.values())
