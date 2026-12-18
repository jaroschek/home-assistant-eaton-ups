"""Config flow for Eaton UPS integration."""

from __future__ import annotations

from typing import Any

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.typing import ConfigType
from voluptuous.schema_builder import Schema

from .api import v3_errors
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
    DOMAIN,
    SNMP_PORT_DEFAULT,
    UPDATE_INTERVAL_MAX,
    UPDATE_INTERVAL_MIN,
    AuthProtocol,
    PrivProtocol,
    SnmpVersion,
)
from .settings import connection_data, entry_options, update_interval


class _UpdateIntervalSelector(NumberSelector):
    """Require whole seconds even when the number box accepts typed decimals."""

    def __call__(self, data: Any) -> int:
        """Validate the interval without rounding or truncating the input."""
        seconds = super().__call__(data)
        if not seconds.is_integer():
            raise vol.Invalid("Enter a whole number of seconds")
        return int(seconds)


_UPDATE_INTERVAL_SELECTOR = _UpdateIntervalSelector(
    NumberSelectorConfig(
        min=UPDATE_INTERVAL_MIN,
        max=UPDATE_INTERVAL_MAX,
        step=1,
        mode=NumberSelectorMode.BOX,
        unit_of_measurement=UnitOfTime.SECONDS,
    )
)


def get_host_schema_config(data: ConfigType) -> Schema:
    """Return the host schema for config flow."""
    return vol.Schema(
        {
            vol.Required(ATTR_NAME, default=data.get(ATTR_NAME)): cv.string,
            vol.Required(ATTR_HOST, default=data.get(ATTR_HOST)): cv.string,
            vol.Required(
                ATTR_PORT, default=data.get(ATTR_PORT, SNMP_PORT_DEFAULT)
            ): cv.port,
            vol.Required(
                ATTR_UPDATE_INTERVAL, default=update_interval(data)
            ): _UPDATE_INTERVAL_SELECTOR,
            vol.Required(
                ATTR_VERSION, default=data.get(ATTR_VERSION) or SnmpVersion.V1
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[e.value for e in SnmpVersion],
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
        }
    )


def get_host_schema_options(data: ConfigType) -> Schema:
    """Return the host schema for options flow."""
    return vol.Schema(
        {
            vol.Required(ATTR_HOST, default=data.get(ATTR_HOST)): cv.string,
            vol.Required(
                ATTR_PORT, default=data.get(ATTR_PORT, SNMP_PORT_DEFAULT)
            ): cv.port,
            vol.Required(
                ATTR_UPDATE_INTERVAL, default=update_interval(data)
            ): _UPDATE_INTERVAL_SELECTOR,
            vol.Required(
                ATTR_VERSION, default=data.get(ATTR_VERSION) or SnmpVersion.V1
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[e.value for e in SnmpVersion],
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
        }
    )


def get_v1_schema(data: ConfigType) -> Schema:
    """Return the v1 schema."""
    return vol.Schema(
        {
            vol.Required(ATTR_COMMUNITY, default=data.get(ATTR_COMMUNITY)): cv.string,
        }
    )


def get_v3_schema(data: ConfigType) -> Schema:
    """Return the v3 schema."""
    return vol.Schema(
        {
            vol.Required(ATTR_USERNAME, default=data.get(ATTR_USERNAME)): cv.string,
            vol.Required(
                ATTR_AUTH_PROTOCOL,
                default=data.get(ATTR_AUTH_PROTOCOL) or AuthProtocol.NO_AUTH,
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[e.value for e in AuthProtocol],
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                ATTR_AUTH_KEY, default=data.get(ATTR_AUTH_KEY) or ""
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            vol.Required(
                ATTR_PRIV_PROTOCOL,
                default=data.get(ATTR_PRIV_PROTOCOL) or PrivProtocol.NO_PRIV,
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[e.value for e in PrivProtocol],
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                ATTR_PRIV_KEY, default=data.get(ATTR_PRIV_KEY) or ""
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
        }
    )


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Eaton UPS."""

    VERSION = 1

    def __init__(self) -> None:
        """Init the ConfigFlow."""
        self.data: ConfigType = {}

    async def async_step_user(self, user_input: ConfigType | None = None) -> FlowResult:
        """Handle the initial step."""
        return await self.async_step_host(host_input=user_input)

    async def async_step_host(self, host_input: ConfigType | None = None) -> FlowResult:
        """Handle the host step."""
        if host_input is not None:
            self.data = dict(host_input)

            if host_input[ATTR_VERSION] == SnmpVersion.V1:
                return await self.async_step_v1()

            if host_input[ATTR_VERSION] == SnmpVersion.V3:
                return await self.async_step_v3()

        return self.async_show_form(
            step_id="host", data_schema=get_host_schema_config(data=self.data)
        )

    async def async_step_v1(self, v1_input: ConfigType | None = None) -> FlowResult:
        """Handle the v1 step."""
        if v1_input is None:
            return self.async_show_form(
                step_id="v1", data_schema=get_v1_schema(self.data)
            )

        self.data.update(v1_input)

        return self.async_create_entry(
            title=self.data[ATTR_NAME], data=connection_data(self.data)
        )

    async def async_step_v3(self, v3_input: ConfigType | None = None) -> FlowResult:
        """Handle the v3 step."""
        errors = v3_errors(v3_input) if v3_input is not None else {}
        if v3_input is None or errors:
            return self.async_show_form(
                step_id="v3",
                data_schema=get_v3_schema({**self.data, **(v3_input or {})}),
                errors=errors,
            )

        self.data.update(v3_input)

        return self.async_create_entry(
            title=self.data[ATTR_NAME], data=connection_data(self.data)
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> OptionsFlow:
        """Options callback for Eaton UPS."""
        return OptionsFlow(config_entry)


class OptionsFlow(config_entries.OptionsFlow):
    """Handle the options flow for Eaton UPS."""

    def __init__(self, entry: ConfigEntry) -> None:
        """Initialize Eaton UPS options flow."""
        self.data = connection_data(entry.data)

    async def async_step_init(self, user_input: ConfigType | None = None) -> FlowResult:
        """Manage the options."""
        return await self.async_step_host(host_input=user_input)

    async def async_step_host(self, host_input: ConfigType | None = None) -> FlowResult:
        """Handle the host step."""
        if host_input is not None:
            self.data.update(host_input)

            if host_input[ATTR_VERSION] == SnmpVersion.V1:
                return await self.async_step_v1()

            if host_input[ATTR_VERSION] == SnmpVersion.V3:
                return await self.async_step_v3()

        return self.async_show_form(
            step_id="host", data_schema=get_host_schema_options(data=self.data)
        )

    async def async_step_v1(self, v1_input: ConfigType | None = None) -> FlowResult:
        """Handle the v1 step."""
        if v1_input is None:
            return self.async_show_form(
                step_id="v1", data_schema=get_v1_schema(self.data)
            )

        self.data.update(v1_input)

        return self._save_settings()

    async def async_step_v3(self, v3_input: ConfigType | None = None) -> FlowResult:
        """Handle the v3 step."""
        errors = v3_errors(v3_input) if v3_input is not None else {}
        if v3_input is None or errors:
            return self.async_show_form(
                step_id="v3",
                data_schema=get_v3_schema({**self.data, **(v3_input or {})}),
                errors=errors,
            )

        self.data.update(v3_input)

        return self._save_settings()

    @callback
    def _save_settings(self) -> FlowResult:
        """Store credentials only in entry data and reload on effective changes."""
        entry = self.config_entry
        data = connection_data(self.data)
        changed = data != connection_data(entry.data)
        self.hass.config_entries.async_update_entry(entry, data=data)
        if changed:
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_create_entry(title="", data=entry_options(entry.options))
