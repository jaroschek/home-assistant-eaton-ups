"""SNMPv3 credential validation at setup and in both flows."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ConfigEntryError
from pysnmp.hlapi.v3arch.asyncio import SnmpEngine

from custom_components.eaton_ups import api as api_module
from custom_components.eaton_ups.api import SnmpApi
from custom_components.eaton_ups.config_flow import ConfigFlow, OptionsFlow
from custom_components.eaton_ups.settings import v3_errors

V3 = {
    "username": "user",
    "auth_protocol": "sha",
    "auth_key": "test passphrase",
    "priv_protocol": "aes",
    "priv_key": "test privacy",
}


@pytest.mark.parametrize(
    ("auth", "auth_key", "privacy", "priv_key", "level"),
    [
        ("no auth", "", "no priv", "", "noAuthNoPriv"),
        ("no auth", "old secret", "no priv", "old secret", "noAuthNoPriv"),
        ("md5", "test passphrase", "no priv", "old secret", "authNoPriv"),
        ("sha", "test passphrase", "aes", "test privacy", "authPriv"),
        ("md5", "", "no priv", "", None),
        ("sha", "test passphrase", "aes", "", None),
        ("no auth", "", "aes", "test privacy", None),
    ],
)
async def test_v3_security_level(
    hass: HomeAssistant,
    entry: ConfigEntry,
    auth: str,
    auth_key: str,
    privacy: str,
    priv_key: str,
    level: str | None,
) -> None:
    """Never use a weaker security level for an invalid saved configuration."""
    api = SnmpApi(MagicMock(spec=SnmpEngine))
    hass.config_entries.async_update_entry(
        entry,
        data={
            "host": "192.0.2.1",
            "version": "3",
            "username": "user",
            "auth_protocol": auth,
            "auth_key": auth_key,
            "priv_protocol": privacy,
            "priv_key": priv_key,
        },
    )
    with patch.object(
        api_module.hlapi.UdpTransportTarget, "create", AsyncMock()
    ) as create:
        if level is None:
            with pytest.raises(ConfigEntryError, match="SNMPv3"):
                await api.setup(entry)
            create.assert_not_awaited()
            return
        await api.setup(entry)
    assert api._credentials.security_level == level
    if auth == "md5":
        assert (
            api._credentials.authentication_protocol
            == api_module.hlapi.USM_AUTH_HMAC96_MD5
        )


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("username", "", "username_required"),
        ("username", " ", "username_required"),
        ("auth_protocol", "unknown", "invalid_protocol"),
        ("priv_protocol", "des", "invalid_protocol"),
    ],
)
async def test_invalid_saved_profile(
    hass: HomeAssistant, entry: ConfigEntry, field: str, value: str, error: str
) -> None:
    """Reject unsupported settings before resolving the SNMP target."""
    data = {**entry.data, "version": "3", **V3, field: value}
    assert v3_errors(data) == {field: error}
    hass.config_entries.async_update_entry(entry, data=data)
    api = SnmpApi(MagicMock(spec=SnmpEngine))
    with (
        patch.object(
            api_module.hlapi.UdpTransportTarget, "create", AsyncMock()
        ) as create,
        pytest.raises(ConfigEntryError, match="SNMPv3"),
    ):
        await api.setup(entry)
    create.assert_not_awaited()


@pytest.mark.parametrize("options", [False, True], ids=["config", "options"])
@pytest.mark.parametrize(
    ("credentials", "field", "message"),
    [
        ({**V3, "username": " "}, "username", "username_required"),
        ({"username": "user", "auth_protocol": "md5"}, "auth_key", "auth_key_required"),
        ({**V3, "auth_key": ""}, "auth_key", "auth_key_required"),
        ({**V3, "priv_key": " "}, "priv_key", "priv_key_required"),
        ({**V3, "auth_protocol": "no auth"}, "auth_protocol", "privacy_requires_auth"),
    ],
)
async def test_v3_validation(
    hass: HomeAssistant,
    entry: ConfigEntry,
    options: bool,
    credentials: dict,
    field: str,
    message: str,
) -> None:
    """An incomplete selection must stay on the form without changing the entry."""
    flow = OptionsFlow(entry) if options else ConfigFlow()
    flow.hass = hass
    if options:
        flow.handler = entry.entry_id
    original = dict(entry.data)
    host = {"name": "Eaton", "host": "192.0.2.1", "port": 161, "version": "3"}
    result = await flow.async_step_host(dict(host))
    with patch.object(hass.config_entries, "async_schedule_reload") as reload_entry:
        result = await flow.async_step_v3(result["data_schema"](credentials))
        assert result["type"] == FlowResultType.FORM
        assert result["step_id"] == "v3"
        assert result["errors"][field] == message
        assert entry.data == original
        assert entry.options == {}
        reload_entry.assert_not_called()
        result = await flow.async_step_v3(result["data_schema"](V3))
        assert result["type"] == FlowResultType.CREATE_ENTRY
        if options:
            await hass.config_entries.options.async_finish_flow(flow, result)
            reload_entry.assert_called_once_with(entry.entry_id)
            assert entry.data.items() >= (host | V3).items()
        else:
            assert result["data"] == host | V3 | {"update_interval": 60}


async def test_no_auth_keys_optional(hass: HomeAssistant) -> None:
    """No-auth SNMPv3 must accept omitted optional keys and store no secrets."""
    flow = ConfigFlow()
    flow.hass = hass
    host = {"name": "Eaton", "host": "192.0.2.1", "port": 161, "version": "3"}
    result = await flow.async_step_user(dict(host))
    result = await flow.async_step_v3(result["data_schema"]({"username": "user"}))
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["data"]["username"] == "user"
    assert result["data"]["auth_protocol"] == "no auth"
    assert result["data"]["priv_protocol"] == "no priv"
    assert not result["data"].get("auth_key")
    assert not result["data"].get("priv_key")
