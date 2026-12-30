"""API for Eaton UPS."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Iterable
from copy import copy
from typing import Literal

import pysnmp.hlapi.v3arch.asyncio as hlapi
from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import ConfigEntryError
from pyasn1.type.base import Asn1Type
from pysnmp.error import PySnmpError
from pysnmp.hlapi.v3arch.asyncio import SnmpEngine
from pysnmp.proto.rfc1902 import ObjectName
from pysnmp.proto.rfc1905 import EndOfMibView, NoSuchInstance, NoSuchObject

from .const import (
    ATTR_AUTH_KEY,
    ATTR_AUTH_PROTOCOL,
    ATTR_COMMUNITY,
    ATTR_HOST,
    ATTR_PORT,
    ATTR_PRIV_KEY,
    ATTR_PRIV_PROTOCOL,
    ATTR_USERNAME,
    ATTR_VERSION,
    SNMP_IDENT_OIDS,
    SNMP_OID_INPUT_FREQUENCY_RFC1628,
    SNMP_PORT_DEFAULT,
    AuthProtocol,
    PrivProtocol,
    SnmpVersion,
)
from .settings import v3_errors

AUTH_MAP = {
    AuthProtocol.NO_AUTH: hlapi.USM_AUTH_NONE,
    AuthProtocol.MD5: hlapi.USM_AUTH_HMAC96_MD5,
    AuthProtocol.SHA: hlapi.USM_AUTH_HMAC96_SHA,
    AuthProtocol.SHA_224: hlapi.USM_AUTH_HMAC128_SHA224,
    AuthProtocol.SHA_256: hlapi.USM_AUTH_HMAC192_SHA256,
    AuthProtocol.SHA_384: hlapi.USM_AUTH_HMAC256_SHA384,
    AuthProtocol.SHA_512: hlapi.USM_AUTH_HMAC384_SHA512,
}

PRIV_MAP = {
    PrivProtocol.NO_PRIV: hlapi.USM_PRIV_NONE,
    PrivProtocol.AES: hlapi.USM_PRIV_CFB128_AES,
    PrivProtocol.AES_192: hlapi.USM_PRIV_CFB192_AES,
    PrivProtocol.AES_256: hlapi.USM_PRIV_CFB256_AES,
    PrivProtocol.DES: hlapi.USM_PRIV_CBC56_DES,
}

SNMP_EXCEPTION_TYPES = (NoSuchObject, NoSuchInstance, EndOfMibView)

_LOGGER = logging.getLogger(__name__)


class SnmpApi:
    """Provide an api for Eaton UPS."""

    _credentials: hlapi.CommunityData | hlapi.UsmUserData
    _target: hlapi.UdpTransportTarget | hlapi.Udp6TransportTarget
    _version: str

    def __init__(self, snmp_engine: SnmpEngine) -> None:
        """Init the SnmpApi."""
        self._snmp_engine = snmp_engine
        # A strategy applies only to this connection and exact group of OIDs.
        self._v1_modes: dict[tuple[str, ...], Literal["get", "next", "split"]] = {}

    async def setup(self, entry: ConfigEntry) -> None:
        """Set up the SNMP transport and credentials."""
        self._v1_modes.clear()
        data = entry.data
        self._version = data[ATTR_VERSION]
        if self._version == SnmpVersion.V1:
            self._credentials = hlapi.CommunityData(data[ATTR_COMMUNITY], mpModel=0)
        elif self._version == SnmpVersion.V3:
            if v3_errors(data):
                raise ConfigEntryError(
                    "Invalid SNMPv3 credentials. Check the authentication and "
                    "privacy settings in the integration options."
                )
            auth = data.get(ATTR_AUTH_PROTOCOL, AuthProtocol.NO_AUTH)
            privacy = data.get(ATTR_PRIV_PROTOCOL, PrivProtocol.NO_PRIV)
            self._credentials = hlapi.UsmUserData(
                data[ATTR_USERNAME],
                data.get(ATTR_AUTH_KEY) if auth != AuthProtocol.NO_AUTH else None,
                data.get(ATTR_PRIV_KEY) if privacy != PrivProtocol.NO_PRIV else None,
                AUTH_MAP[auth],
                PRIV_MAP[privacy],
            )

        address = (data[ATTR_HOST], data.get(ATTR_PORT, SNMP_PORT_DEFAULT))
        try:
            self._target = await hlapi.UdpTransportTarget.create(address, timeout=10)
        except PySnmpError:
            self._target = await hlapi.Udp6TransportTarget.create(address, timeout=10)

    @staticmethod
    def construct_object_types(oids: Iterable[str]) -> list[hlapi.ObjectType]:
        """Prepare desired objects from a list of OIDs."""
        return [hlapi.ObjectType(hlapi.ObjectIdentity(oid.rstrip("."))) for oid in oids]

    def _request_target(
        self, timeout: float | None
    ) -> hlapi.UdpTransportTarget | hlapi.Udp6TransportTarget:
        """Use a single attempt for time-limited reads without changing the UPS target."""
        if timeout is None:
            return self._target
        # Cancelling an asyncio wait alone does not stop PySNMP's transport retries.
        target = copy(self._target)
        target.timeout = timeout
        target.retries = 0
        return target

    async def get(
        self,
        oids: Iterable[str],
        *,
        timeout: float | None = None,
        discover: bool = False,
    ) -> dict[str, int | float | str]:
        """Read OIDs, preferring a sparse GETNEXT for optional v1 scalars."""
        requested = tuple(oids)
        if not requested:
            return {}
        target = self._request_target(timeout)
        if discover and self._version == SnmpVersion.V1:
            data = await self._get_v1_next(requested, target, discover=True)
            if data is not None:
                return data
        return await self._get_batch(requested, target)

    async def _get_batch(
        self,
        requested: tuple[str, ...],
        target: hlapi.UdpTransportTarget | hlapi.Udp6TransportTarget,
    ) -> dict[str, int | float | str]:
        """Adapt SNMPv1 reads to explicit agent errors, retaining all requested OIDs."""
        remaining = list(requested)
        mode = self._v1_modes.get(requested)
        while remaining:
            if mode == "split":
                # Both subrequests shrink. If either fails, discard the partial result.
                mid = len(requested) // 2
                left = await self._get_batch(requested[:mid], target)
                right = await self._get_batch(requested[mid:], target)
                return left | right

            if mode == "next":
                # On an incompatible reply, use the indexed GET loop for this
                # batch until setup runs again. Keep retrying every OID.
                mode = self._v1_modes[requested] = "get"
                data = await self._get_v1_next(requested, target)
                if data is not None:
                    self._v1_modes[requested] = "next"
                    return data

            _LOGGER.debug("Get OID(s) %s", remaining)
            error, status, index, bindings = await hlapi.get_cmd(
                self._snmp_engine,
                self._credentials,
                target,
                hlapi.ContextData(),
                *self.construct_object_types(remaining),
                lookupMib=False,
            )
            if status and not error and self._version == SnmpVersion.V1:
                if status == 1 and len(remaining) > 1:
                    # tooBig. Split only on explicit feedback, never on a timeout.
                    mode = self._v1_modes[requested] = "split"
                    continue
                if status == 2 and 0 < index <= len(remaining):
                    # noSuchName. One missing scalar invalidates the entire GET.
                    missing = remaining.pop(index - 1)
                    _LOGGER.debug("Skip unsupported OID %s", missing)
                    if mode is None and len(remaining) > 1:
                        mode = "next"
                    continue
            if error or status:
                raise RuntimeError(f"Got SNMP error: {error} {status} {index}")
            return self._decode_bindings(bindings)
        return {}

    async def _get_v1_next(
        self,
        requested: tuple[str, ...],
        target: hlapi.UdpTransportTarget | hlapi.Udp6TransportTarget,
        *,
        discover: bool = False,
    ) -> dict[str, int | float | str] | None:
        """Read a sparse batch in a single GETNEXT, checking each exact response OID."""
        cursors = []
        for oid in requested:
            if oid.endswith(".0"):
                cursors.append(oid[:-2])
            elif oid == SNMP_OID_INPUT_FREQUENCY_RFC1628:
                # The UPS-MIB input line index starts at one.
                cursors.append(oid[:-1] + "0")
            else:
                return None

        error, status, index, bindings = await hlapi.next_cmd(
            self._snmp_engine,
            self._credentials,
            target,
            hlapi.ContextData(),
            *self.construct_object_types(cursors),
            lookupMib=False,
        )
        if error:
            raise RuntimeError(f"Got SNMP error: {error} {status} {index}")
        if discover and status == 2 and 0 < index <= len(requested):
            # A cursor past the last accessible object can invalidate the whole
            # v1 request. Retry only the other discovery cursors.
            rest = requested[: index - 1] + requested[index:]
            return await self._get_v1_next(rest, target, discover=True) if rest else {}
        if status == 1 or (status == 2 and 0 < index <= len(requested)):
            return None
        if status:
            raise RuntimeError(f"Got SNMP error: {error} {status} {index}")
        if len(bindings) != len(requested):
            return None
        # A missing scalar may return another object's value in the same slot.
        matches = [
            pair
            for oid, pair in zip(requested, bindings, strict=True)
            if str(pair[0]) == oid
        ]
        return self._decode_bindings(matches) if matches or discover else None

    def _decode_bindings(
        self, bindings: Iterable[tuple[ObjectName, Asn1Type]]
    ) -> dict[str, int | float | str]:
        """Decode raw numeric OID/value pairs without resolving MIB labels."""
        data = {}
        for oid, raw_value in bindings:
            key = str(oid)
            value = self.cast(raw_value, as_text=key in SNMP_IDENT_OIDS)
            if value is not None:
                data[key] = value
        return data

    async def get_bulk(
        self,
        oids: Iterable[str],
        count: int,
        start_from: int = 1,
    ) -> list[dict[str, int | float | str]]:
        """Get the requested number of rows from SNMP table columns."""
        return [row async for row in self.iter_bulk(oids, count, start_from)]

    async def _bulk_request(
        self,
        target: hlapi.UdpTransportTarget | hlapi.Udp6TransportTarget,
        remaining: int,
        var_binds: Iterable[hlapi.ObjectType | tuple[ObjectName, Asn1Type]],
    ) -> tuple:
        """Request up to four rows, keeping the agent's status and raw OIDs."""
        return await hlapi.bulk_cmd(
            self._snmp_engine,
            self._credentials,
            target,
            hlapi.ContextData(),
            0,
            min(4, remaining),
            *var_binds,
            lookupMib=False,
        )

    async def iter_column(
        self, prefix: str, count: int, *, timeout: float | None = None
    ) -> AsyncIterator[tuple[str, int | float | str]]:
        """Read a sparse column, returning early only at a confirmed boundary."""
        root = ObjectName(prefix.rstrip("."))
        cursor = root
        target = self._request_target(timeout)
        remaining = count
        while remaining > 0:
            error, status, index, bindings = await self._bulk_request(
                target, remaining, self.construct_object_types([str(cursor)])
            )
            # Unlike optional phase columns, a missing alarm column must not
            # turn an incomplete read into a successful end of the walk.
            if error or status:
                raise RuntimeError(f"Got SNMP error: {error} {status} {index}")
            if not bindings:
                raise RuntimeError("Empty SNMP column response")
            for oid, raw_value in bindings:
                if isinstance(raw_value, EndOfMibView):
                    return
                if (
                    isinstance(raw_value, (NoSuchInstance, NoSuchObject))
                    or oid <= cursor
                ):
                    raise RuntimeError(f"Invalid SNMP column response at {oid}")
                if not root.isPrefixOf(oid):
                    return
                value = self.cast(raw_value)
                if value is None:
                    raise RuntimeError(f"Missing SNMP column value at {oid}")
                yield str(oid), value
                remaining -= 1
                if not remaining:
                    return
                cursor = oid

    async def iter_bulk(
        self,
        oids: Iterable[str],
        count: int,
        start_from: int = 1,
        *,
        timeout: float | None = None,
    ) -> AsyncIterator[dict[str, int | float | str]]:
        """Yield each row as it arrives, even if a later request fails."""
        roots = [oid.rstrip(".") for oid in oids]
        _LOGGER.debug("Get %s bulk OID(s) %s", count, roots)
        if count <= 0 or not roots:
            return

        request_oids = roots
        if start_from > 1:
            request_oids = [f"{root}.{start_from - 1}" for root in roots]

        target = self._request_target(timeout)
        remaining = count
        var_binds = self.construct_object_types(request_oids)
        while remaining and roots:
            width = len(roots)
            (
                error_indication,
                error_status,
                error_index,
                var_bind_table,
            ) = await self._bulk_request(target, remaining, var_binds)

            if (
                not error_indication
                and error_status == 2
                and self._version == SnmpVersion.V1
                and 0 < error_index <= width
            ):
                # PySNMP uses GETNEXT for v1. A column at the end of the
                # accessible MIB invalidates the whole row. Retry its peers
                # from their previous cursors without consuming a row.
                roots.pop(error_index - 1)
                var_binds.pop(error_index - 1)
                continue

            if error_indication or error_status:
                raise RuntimeError(
                    f"Got SNMP error: {error_indication} {error_status} {error_index}"
                )

            rows = [
                var_bind_table[index : index + width]
                for index in range(0, len(var_bind_table), width)
                if len(var_bind_table[index : index + width]) == width
            ]
            if not rows:
                break

            for row in rows:
                items = {}
                finished = True
                for root, (oid, raw_value) in zip(roots, row, strict=True):
                    oid = str(oid)
                    if not oid.startswith(f"{root}.") or isinstance(
                        raw_value, SNMP_EXCEPTION_TYPES
                    ):
                        continue
                    finished = False
                    if (value := self.cast(raw_value)) is not None:
                        items[oid] = value

                if finished:
                    return
                yield items
                remaining -= 1
                if not remaining:
                    return

            var_binds = list(rows[-1])

    async def get_bulk_auto(
        self,
        oids: Iterable[str],
        count_oid: str,
        start_from: int = 1,
    ) -> list[dict[str, int | float | str]]:
        """Get table rows using the count reported by the device."""
        data = await self.get([count_oid])
        return await self.get_bulk(oids, int(data.get(count_oid, 0)), start_from)

    @staticmethod
    def cast(value: Asn1Type, *, as_text: bool = False) -> int | float | str | None:
        """Cast an SNMP value, treating missing readings as unknown."""
        if isinstance(value, SNMP_EXCEPTION_TYPES):
            return None
        if as_text:
            return str(value) or None
        try:
            return int(value)
        except ValueError, TypeError:
            try:
                return float(value)
            except ValueError, TypeError:
                return str(value) or None
