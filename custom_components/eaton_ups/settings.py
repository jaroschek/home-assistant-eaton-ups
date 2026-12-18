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
    ATTR_UPDATE_INTERVAL,
    ATTR_USERNAME,
    ATTR_VERSION,
    SNMP_PORT_DEFAULT,
    UPDATE_INTERVAL_DEFAULT,
    UPDATE_INTERVAL_MAX,
    UPDATE_INTERVAL_MIN,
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
    ATTR_UPDATE_INTERVAL,
    ATTR_VERSION,
}


def v3_errors(data: Mapping[str, Any]) -> dict[str, str]:
    """Validate SNMPv3 settings before saving a profile or creating a client."""
    errors = {}
    auth = data.get(ATTR_AUTH_PROTOCOL, AuthProtocol.NO_AUTH)
    privacy = data.get(ATTR_PRIV_PROTOCOL, PrivProtocol.NO_PRIV)
    if not (data.get(ATTR_USERNAME) or "").strip():
        errors[ATTR_USERNAME] = "username_required"
    if auth not in AuthProtocol:
        errors[ATTR_AUTH_PROTOCOL] = "invalid_protocol"
    if privacy not in PrivProtocol:
        errors[ATTR_PRIV_PROTOCOL] = "invalid_protocol"
    if privacy != PrivProtocol.NO_PRIV and auth == AuthProtocol.NO_AUTH:
        errors[ATTR_AUTH_PROTOCOL] = "privacy_requires_auth"
    if auth != AuthProtocol.NO_AUTH and not (data.get(ATTR_AUTH_KEY) or "").strip():
        errors[ATTR_AUTH_KEY] = "auth_key_required"
    if privacy != PrivProtocol.NO_PRIV and not (data.get(ATTR_PRIV_KEY) or "").strip():
        errors[ATTR_PRIV_KEY] = "priv_key_required"
    return errors


def update_interval(data: Mapping[str, Any]) -> int:
    """Keep valid polling intervals and apply safe defaults to older entries."""
    seconds = data.get(ATTR_UPDATE_INTERVAL)
    if not isinstance(seconds, int) or not 0 < seconds <= UPDATE_INTERVAL_MAX:
        return UPDATE_INTERVAL_DEFAULT
    return max(UPDATE_INTERVAL_MIN, seconds)


def connection_data(data: Mapping[str, Any]) -> dict[str, Any]:
    """Keep only credentials used by the selected SNMP security level."""
    result = dict(data)
    result.setdefault(ATTR_PORT, SNMP_PORT_DEFAULT)
    result[ATTR_UPDATE_INTERVAL] = update_interval(data)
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
