"""SNMP engine isolation and transport lifetime for multi-integration setups."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.snmp.util import async_get_snmp_engine
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from custom_components import eaton_ups as integration


@pytest.mark.parametrize(
    "profile",
    [
        {"version": "1", "community": "public"},
        {"version": "3", "username": "shared"},
    ],
)
async def test_entry_engine_isolation(
    hass: HomeAssistant, entry: ConfigEntry, profile: dict
) -> None:
    """Both community and user profiles must be independent of the HA engine."""
    shared = await async_get_snmp_engine(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, **profile})
    engine = await integration._async_entry_engine(hass, entry)
    assert engine is not shared
    assert engine.cache["mibViewController"].mibBuilder is engine.get_mib_builder()
    with (
        patch.object(engine, "close_dispatcher") as close,
        patch.object(shared, "close_dispatcher") as close_shared,
    ):
        await entry._async_process_on_unload(hass)
        close.assert_called_once_with()
        close_shared.assert_not_called()
        assert await async_get_snmp_engine(hass) is shared


async def test_reload_gets_fresh_engine(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """An entry must not inherit cached credentials after a reload."""
    first = await integration._async_entry_engine(hass, entry)
    await entry._async_process_on_unload(hass)
    second = await integration._async_entry_engine(hass, entry)
    assert first is not second
    assert first.cache is not second.cache
    await entry._async_process_on_unload(hass)


@pytest.mark.parametrize("unload", [True, False])
async def test_transport_cleanup(
    hass: HomeAssistant, entry: ConfigEntry, unload: bool
) -> None:
    """Clean up on shutdown or earlier setup failure without a second close."""
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, "version": "3", "username": "reader"}
    )
    engine = MagicMock()
    with (
        patch.object(integration, "_create_snmp_engine", return_value=engine),
        patch.object(
            integration.SnmpApi, "setup", AsyncMock(side_effect=ConfigEntryNotReady)
        ),
        pytest.raises(ConfigEntryNotReady),
    ):
        await integration.async_setup_entry(hass, entry)

    if unload:
        await entry._async_process_on_unload(hass)
        engine.close_dispatcher.assert_called_once_with()
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    engine.close_dispatcher.assert_called_once_with()
