"""Regression tests for SNMPv1 scalar reads on older Eaton cards."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntry
from pysnmp.proto.rfc1902 import Integer, ObjectName, OctetString

from custom_components.eaton_ups import api as api_module
from custom_components.eaton_ups.api import SnmpApi
from custom_components.eaton_ups.const import (
    SNMP_OID_ALARMS_PRESENT,
    SNMP_OID_ALARMS_PRESENT_XUPS,
    SNMP_OID_CONFIG_LOW_BATTERY_TIME,
    SNMP_OID_IDENT_SERIAL_NUMBER,
    SNMP_OID_INPUT_FREQUENCY_RFC1628,
    SnmpVersion,
)

A = SNMP_OID_ALARMS_PRESENT
B = SNMP_OID_ALARMS_PRESENT_XUPS
C = SNMP_OID_CONFIG_LOW_BATTERY_TIME
BATCH = (A, B, C)
MISSING = (None, 2, 1, [])
TOO_BIG = (None, 1, 0, [])


def reply(*items):
    """Build a flat PySNMP reply."""
    return None, 0, 0, [(ObjectName(oid), Integer(value)) for oid, value in items]


@pytest.fixture
def api() -> SnmpApi:
    """Use a separate engine and transport for each test."""
    inst = SnmpApi(MagicMock())
    inst._version = SnmpVersion.V1
    inst._target = MagicMock()
    inst._credentials = MagicMock()
    return inst


async def test_exact_oids_and_recovery(api: SnmpApi) -> None:
    """Ignore adjacent OIDs and immediately see a counter absent at setup."""
    adjacent = "1.3.6.1.2.1.33.1.6.2.1.2.99"
    reduced = reply((adjacent, 123), (B, 0), (B, 77))
    full = reply((A, 1), (B, 2), (C, 5))
    with (
        patch.object(
            api_module.hlapi, "get_cmd", AsyncMock(return_value=MISSING)
        ) as get,
        patch.object(
            api_module.hlapi,
            "next_cmd",
            AsyncMock(side_effect=[reduced, full, reduced]),
        ) as next_cmd,
    ):
        assert await api.get(iter(BATCH)) == {B: 0}
        assert await api.get(BATCH) == {A: 1, B: 2, C: 5}
        assert await api.get(BATCH) == {B: 0}
        get.assert_awaited_once()
        assert get.await_args.kwargs["lookupMib"] is False
        assert next_cmd.await_count == 3
        assert all(
            call.kwargs["lookupMib"] is False for call in next_cmd.await_args_list
        )


async def test_cursors_and_text(api: SnmpApi) -> None:
    """Probe the exact instance and preserve leading zeros in text values."""
    serial, freq = SNMP_OID_IDENT_SERIAL_NUMBER, SNMP_OID_INPUT_FREQUENCY_RFC1628
    binds = [
        (ObjectName(B), Integer(1)),
        (ObjectName(serial), OctetString("00123")),
        (ObjectName(freq), Integer(500)),
    ]
    with (
        patch.object(api_module.hlapi, "get_cmd", AsyncMock(return_value=MISSING)),
        patch.object(
            api_module.hlapi, "next_cmd", AsyncMock(return_value=(None, 0, 0, binds))
        ),
        patch.object(
            api_module.hlapi, "ObjectIdentity", wraps=api_module.hlapi.ObjectIdentity
        ) as identity,
    ):
        assert await api.get([A, serial, freq]) == {serial: "00123", freq: 500}
        assert [x.args[0] for x in identity.call_args_list[-3:]] == [
            A[:-2],
            serial[:-2],
            freq[:-1] + "0",
        ]


async def test_optional_scalar_discovery(api: SnmpApi) -> None:
    """Ignore adjacent OIDs and drop only cursors past the end of the MIB."""
    humidity = "1.3.6.1.4.1.534.1.6.4.0"
    remote = "1.3.6.1.4.1.534.1.6.5.0"
    count = "1.3.6.1.4.1.534.6.8.1.1.1.0"
    with (
        patch.object(api_module.hlapi, "get_cmd", AsyncMock()) as get,
        patch.object(
            api_module.hlapi,
            "next_cmd",
            AsyncMock(
                side_effect=[
                    (None, 2, 3, []),
                    reply((remote, 99), (remote, 0)),
                    reply((B, 1), (B, 2)),
                ]
            ),
        ) as probe,
    ):
        assert await api.get([humidity, remote, count], discover=True, timeout=2) == {
            remote: 0
        }
        assert await api.get([humidity, remote], discover=True, timeout=2) == {}
        assert [len(call.args) - 4 for call in probe.await_args_list] == [3, 2, 2]
        assert all(call.args[2].retries == 0 for call in probe.await_args_list)
        get.assert_not_awaited()


@pytest.mark.parametrize(
    "unsupported", [MISSING, TOO_BIG, reply((A, 9)), reply((B, 1), (C, 5), (B, 7))]
)
async def test_unsupported_next_uses_exact_gets(
    api: SnmpApi, unsupported: tuple
) -> None:
    """Malformed or unusable probes leave the indexed retry loop in place."""
    reads = [MISSING, reply((B, 0), (C, 6)), reply((A, 1), (B, 0), (C, 6))]
    with (
        patch.object(api_module.hlapi, "get_cmd", AsyncMock(side_effect=reads)),
        patch.object(
            api_module.hlapi, "next_cmd", AsyncMock(return_value=unsupported)
        ) as next_cmd,
    ):
        assert await api.get(BATCH) == {B: 0, C: 6}
        assert await api.get(BATCH) == {A: 1, B: 0, C: 6}
        next_cmd.assert_awaited_once()


@pytest.mark.parametrize(
    "failed",
    [("Timeout", 0, 0, []), (None, 2, 0, []), (None, 2, 4, []), (None, 6, 1, [])],
)
async def test_bad_probe_does_not_assert_clear(api: SnmpApi, failed: tuple) -> None:
    """Propagate transport errors and invalid error indices."""
    with (
        patch.object(
            api_module.hlapi,
            "get_cmd",
            AsyncMock(side_effect=[MISSING, reply((A, 1), (B, 1), (C, 1))]),
        ),
        patch.object(
            api_module.hlapi, "next_cmd", AsyncMock(return_value=failed)
        ) as next_cmd,
    ):
        with pytest.raises(RuntimeError, match="Got SNMP error"):
            await api.get(BATCH)
        assert await api.get(BATCH) == {A: 1, B: 1, C: 1}
        next_cmd.assert_awaited_once()


async def test_split_on_too_big(api: SnmpApi) -> None:
    """Keep the per-device request size and propagate partial failures."""
    data = [
        TOO_BIG,
        reply((A, 1)),
        reply((B, 0), (C, 4)),
        reply((A, 0)),
        ("Timeout", 0, 0, []),
    ]
    with (
        patch.object(api_module.hlapi, "get_cmd", AsyncMock(side_effect=data)) as get,
        patch.object(api_module.hlapi, "next_cmd", AsyncMock()) as next_cmd,
    ):
        assert await api.get(BATCH, timeout=5) == {A: 1, B: 0, C: 4}
        with pytest.raises(RuntimeError, match="Timeout"):
            await api.get(BATCH, timeout=5)
        assert [len(call.args) - 4 for call in get.await_args_list] == [3, 1, 2, 1, 2]
        assert all(call.args[2].retries == 0 for call in get.await_args_list)
        next_cmd.assert_not_called()


@pytest.mark.parametrize(
    ("version", "oids", "error"),
    [
        ("3", BATCH, TOO_BIG),
        ("3", BATCH, MISSING),
        ("1", [A], TOO_BIG),
        ("1", BATCH, ("Timeout", 1, 0, [])),
    ],
)
async def test_no_incorrect_retry(
    api: SnmpApi, version: str, oids, error: tuple
) -> None:
    """No splitting on transport errors, SNMPv3 or a single OID."""
    api._version = version
    with (
        patch.object(api_module.hlapi, "get_cmd", AsyncMock(return_value=error)) as get,
        patch.object(api_module.hlapi, "next_cmd", AsyncMock()) as next_cmd,
    ):
        with pytest.raises(RuntimeError, match="Got SNMP error"):
            await api.get(oids)
        get.assert_awaited_once()
        next_cmd.assert_not_called()


async def test_connection_and_batch_isolation(api: SnmpApi, entry: ConfigEntry) -> None:
    """Reconfiguration and a different group both start with ordinary GET."""
    group2 = (B, A, C)
    with (
        patch.object(
            api_module.hlapi,
            "get_cmd",
            AsyncMock(side_effect=[MISSING, reply((B, 0)), reply((A, 1))]),
        ) as get,
        patch.object(
            api_module.hlapi,
            "next_cmd",
            AsyncMock(return_value=reply((B, 0), (B, 3), (B, 3))),
        ) as next_cmd,
        patch.object(
            api_module.hlapi.UdpTransportTarget,
            "create",
            AsyncMock(return_value=MagicMock()),
        ),
    ):
        assert await api.get(BATCH) == {B: 3}
        assert await api.get(group2) == {B: 0}
        await api.setup(entry)
        assert await api.get(BATCH) == {A: 1}
        assert get.await_count == 3
        next_cmd.assert_awaited_once()
