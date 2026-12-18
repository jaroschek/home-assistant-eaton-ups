"""Tests for recoverable setup failures."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from pysnmp.error import PySnmpError

from custom_components import eaton_ups as integration


async def test_unresolved_host_retries(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Home Assistant must retry an entry whose hostname cannot be resolved."""
    with (
        patch.object(
            integration, "_async_entry_engine", AsyncMock(return_value=MagicMock())
        ),
        patch.object(
            integration.SnmpApi,
            "setup",
            AsyncMock(side_effect=PySnmpError("Unknown host")),
        ),
        pytest.raises(ConfigEntryNotReady, match="Unable to resolve SNMP host"),
    ):
        await integration.async_setup_entry(hass, entry)


async def test_clean_legacy_credentials_on_setup(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Clean up previous mirrored secrets even before an options dialog is opened."""
    data = {**entry.data, "username": "unused", "auth_key": "old key"}
    hass.config_entries.async_update_entry(
        entry, data=data, options={**data, "other": 1}
    )
    with (
        patch.object(integration, "_async_entry_engine", AsyncMock()),
        patch.object(integration.SnmpApi, "setup", AsyncMock()),
        patch.object(
            integration.SnmpCoordinator,
            "async_config_entry_first_refresh",
            AsyncMock(side_effect=ConfigEntryNotReady),
        ),
        pytest.raises(ConfigEntryNotReady),
    ):
        await integration.async_setup_entry(hass, entry)
    assert entry.options == {"other": 1}
    assert entry.data == {
        "host": "192.0.2.1",
        "port": 161,
        "update_interval": 60,
        "version": "1",
        "community": "public",
    }
