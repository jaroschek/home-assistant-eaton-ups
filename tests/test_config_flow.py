"""Tests for connection settings and reloads."""

from unittest.mock import patch

import pytest
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.eaton_ups.config_flow import (
    ConfigFlow,
    OptionsFlow,
    get_host_schema_config,
    get_host_schema_options,
)

V3 = {
    "username": "user",
    "auth_protocol": "sha",
    "auth_key": "test passphrase",
    "priv_protocol": "aes",
    "priv_key": "test privacy",
}


@pytest.mark.parametrize(
    ("settings", "expected"),
    [({}, 60), ({"update_interval": 5}, 5), ({"update_interval": 15}, 15)],
)
async def test_config_interval(
    hass: HomeAssistant, settings: dict, expected: int
) -> None:
    """Save whole seconds from the setup form, including its default."""
    flow = ConfigFlow()
    flow.hass = hass
    result = await flow.async_step_user()
    host = {"name": "Rack", "host": "192.0.2.1", "version": "1", **settings}
    result = await flow.async_step_host(result["data_schema"](host))
    result = await flow.async_step_v1(result["data_schema"]({"community": "public"}))
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert isinstance(result["data"]["update_interval"], int)
    assert result["data"]["update_interval"] == expected


@pytest.mark.parametrize("seconds", [-1, 0, 4, 5.5, 1e20, "invalid"])
def test_invalid_interval(seconds: float | str) -> None:
    """Both forms reject invalid intervals without rounding them."""
    host = {"host": "192.0.2.1", "version": "1", "update_interval": seconds}
    with pytest.raises(vol.Invalid) as setup_error:
        get_host_schema_config({})({"name": "Rack", **host})
    with pytest.raises(vol.Invalid) as options_error:
        get_host_schema_options({})(host)
    assert setup_error.value.path == options_error.value.path == ["update_interval"]


async def save_options(
    hass: HomeAssistant, entry: ConfigEntry, host: dict, credentials: dict
) -> None:
    """Submit both forms, including schema defaults, and finish the flow."""
    flow = OptionsFlow(entry)
    flow.hass = hass
    flow.handler = entry.entry_id
    result = await flow.async_step_init()
    result = await flow.async_step_host(result["data_schema"](host))
    assert result["step_id"] == f"v{host['version']}"
    result = await getattr(flow, f"async_step_v{host['version']}")(
        result["data_schema"](credentials)
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    await hass.config_entries.options.async_finish_flow(flow, result)


@pytest.mark.parametrize(
    ("host", "credentials"),
    [
        (
            {"host": "192.0.2.1", "port": 161, "version": "1", "update_interval": 15},
            {"community": "public"},
        ),
        ({"host": "192.0.2.2", "port": 1161, "version": "1"}, {"community": "public"}),
        ({"host": "192.0.2.1", "port": 161, "version": "1"}, {"community": "changed"}),
        ({"host": "192.0.2.1", "port": 161, "version": "3"}, V3),
    ],
)
async def test_options_reload(
    hass: HomeAssistant, entry: ConfigEntry, host: dict, credentials: dict
) -> None:
    """Reload once on changes, and never mirror credentials into options."""
    with patch.object(hass.config_entries, "async_schedule_reload") as reload_entry:
        await save_options(hass, entry, host, credentials)
        reload_entry.assert_called_once_with(entry.entry_id)
        assert entry.data == {"update_interval": 60, **host, **credentials}
        assert entry.options == {}
        await save_options(hass, entry, host, credentials)
        reload_entry.assert_called_once_with(entry.entry_id)


@pytest.mark.parametrize("legacy_options", [False, True])
async def test_unchanged_options_do_not_reload(
    hass: HomeAssistant, entry: ConfigEntry, legacy_options: bool
) -> None:
    """Saving unchanged defaults and removing stale options must not reload."""
    if legacy_options:
        hass.config_entries.async_update_entry(
            entry, options={**entry.data, "auth_key": "stale", "other": 1}
        )
    with patch.object(hass.config_entries, "async_schedule_reload") as reload_entry:
        await save_options(
            hass, entry, {"host": "192.0.2.1", "version": "1"}, {"community": "public"}
        )
        reload_entry.assert_not_called()
    assert entry.options == ({"other": 1} if legacy_options else {})


async def test_options_remove_inactive_credentials(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Switching protocols and versions removes credentials no longer in use."""
    host = {"host": "192.0.2.1", "port": 161, "version": "3", "update_interval": 15}
    hass.config_entries.async_update_entry(entry, data=host | V3, options=host | V3)
    with patch.object(hass.config_entries, "async_schedule_reload") as reload_entry:
        await save_options(hass, entry, host, {**V3, "priv_protocol": "no priv"})
        assert "priv_key" not in entry.data
        assert entry.data["auth_key"] == V3["auth_key"]
        assert entry.options == {}
        await save_options(
            hass,
            entry,
            host,
            {
                **V3,
                "auth_protocol": "no auth",
                "priv_protocol": "no priv",
            },
        )
        assert "auth_key" not in entry.data
        await save_options(
            hass, entry, {**host, "version": "1"}, {"community": "public"}
        )
        assert entry.data == {**host, "version": "1", "community": "public"}
        assert reload_entry.call_count == 3
