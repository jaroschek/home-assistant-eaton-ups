"""SNMP connection settings shared by setup and the configuration flows."""

from collections.abc import Mapping
from typing import Any

from .const import (
    ATTR_AUTH_KEY,
    ATTR_AUTH_PROTOCOL,
    ATTR_COMMUNITY,
    ATTR_HOST,
    ATTR_NAME,
    ATTR_PORT,
    ATTR_PRIV_KEY,
    ATTR_PRIV_PROTOCOL,
    ATTR_USERNAME,
    ATTR_VERSION,
    SNMP_PORT_DEFAULT,
    AuthProtocol,
    PrivProtocol,
    SnmpVersion,
)

_V3_FIELDS = {
    ATTR_USERNAME,
    ATTR_AUTH_PROTOCOL,
    ATTR_AUTH_KEY,
    ATTR_PRIV_PROTOCOL,
    ATTR_PRIV_KEY,
}
_ENTRY_FIELDS = _V3_FIELDS | {
    ATTR_COMMUNITY,
    ATTR_HOST,
    ATTR_NAME,
    ATTR_PORT,
    ATTR_VERSION,
}


def connection_data(data: Mapping[str, Any]) -> dict[str, Any]:
    """Keep only credentials used by the selected SNMP security level."""
    result = dict(data)
    result.setdefault(ATTR_PORT, SNMP_PORT_DEFAULT)
    if result[ATTR_VERSION] == SnmpVersion.V1:
        for field in _V3_FIELDS:
            result.pop(field, None)
    else:
        result.pop(ATTR_COMMUNITY, None)
        if (
            result.setdefault(ATTR_AUTH_PROTOCOL, AuthProtocol.NO_AUTH)
            == AuthProtocol.NO_AUTH
        ):
            result.pop(ATTR_AUTH_KEY, None)
        if (
            result.setdefault(ATTR_PRIV_PROTOCOL, PrivProtocol.NO_PRIV)
            == PrivProtocol.NO_PRIV
        ):
            result.pop(ATTR_PRIV_KEY, None)
    return result


def entry_options(options: Mapping[str, Any]) -> dict[str, Any]:
    """Remove settings duplicated by earlier versions of the options flow."""
    return {key: value for key, value in options.items() if key not in _ENTRY_FIELDS}
