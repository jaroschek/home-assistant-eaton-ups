"""The Eaton UPS integration."""

from homeassistant.components.snmp.util import async_get_snmp_engine
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pysnmp.error import PySnmpError

from .api import SnmpApi
from .const import DOMAIN, PLATFORMS, SNMP_OID_IDENT_SERIAL_NUMBER
from .coordinator import SnmpCoordinator
from .settings import connection_data, entry_options


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Eaton UPS from a config entry."""
    data = connection_data(entry.data)
    options = entry_options(entry.options)
    if entry.data != data or entry.options != options:
        hass.config_entries.async_update_entry(entry, data=data, options=options)

    snmp_engine = await async_get_snmp_engine(hass)
    api = SnmpApi(snmp_engine)
    try:
        await api.setup(entry)
    except PySnmpError as err:
        raise ConfigEntryNotReady(f"Unable to resolve SNMP host: {err}") from err
    coordinator = SnmpCoordinator(hass=hass, entry=entry, api=api)
    await coordinator.async_config_entry_first_refresh()

    coordinator.device_identifier = _async_device_identifier(
        hass, entry, coordinator.data.get(SNMP_OID_IDENT_SERIAL_NUMBER)
    )
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, config_entry: ConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """Remove a config entry from a device."""
    return True


@callback
def _async_device_identifier(
    hass: HomeAssistant, entry: ConfigEntry, serial: str | int | None
) -> str:
    """Keep the original registry identity, including legacy host or name IDs."""
    devices = dr.async_get(hass)
    registered = {
        value: device
        for device in dr.async_entries_for_config_entry(devices, entry.entry_id)
        for domain, value in device.identifiers
        if domain == DOMAIN
    }
    identifier = str(serial) if serial not in (None, "") else entry.entry_id
    if len(registered) == 1:
        previous, device = next(iter(registered.items()))
        # Never follow a changed host, display name or temporarily missing OID.
        identifier = str(previous) if previous not in ("", None) else entry.entry_id
        if previous != identifier:
            devices.async_update_device(
                device.id,
                new_identifiers=(device.identifiers - {(DOMAIN, previous)})
                | {(DOMAIN, identifier)},
            )

    # 1.5.x used an empty serial literally. Replace just that prefix in place
    # so the entity IDs, device links, customizations and history survive.
    entities = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(entities, entry.entry_id):
        if entity.platform != DOMAIN or not entity.unique_id.startswith(
            f"{DOMAIN}__1.3.6.1."
        ):
            continue
        oid = entity.unique_id.removeprefix(f"{DOMAIN}__")
        new_id = f"{DOMAIN}_{identifier}_{oid}"
        if entities.async_get_entity_id(entity.domain, DOMAIN, new_id) is None:
            entities.async_update_entity(entity.entity_id, new_unique_id=new_id)
    return identifier
