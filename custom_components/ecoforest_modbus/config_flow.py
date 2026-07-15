"""Config flow for Ecoforest EcoGeo (Modbus)."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from pymodbus import FramerType

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ALIAS, CONF_HOST, CONF_PORT

from .api import EcoforestModbusError, EcoGeoModbusApi
from .const import (
    CONF_ADDRESS_OFFSET,
    CONF_CONNECTION_TYPE,
    CONF_UNIT_ID,
    CONNECTION_TYPE_RTU_OVER_TCP,
    CONNECTION_TYPE_TCP,
    CONNECTION_TYPES,
    DEFAULT_ADDRESS_OFFSET,
    DEFAULT_PORT,
    DEFAULT_UNIT_ID,
    DOMAIN,
    MANUFACTURER,
)

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.Coerce(int),
        vol.Required(CONF_CONNECTION_TYPE, default=CONNECTION_TYPE_RTU_OVER_TCP): vol.In(CONNECTION_TYPES),
        vol.Required(CONF_UNIT_ID, default=DEFAULT_UNIT_ID): vol.Coerce(int),
        vol.Optional(CONF_ADDRESS_OFFSET, default=DEFAULT_ADDRESS_OFFSET): vol.Coerce(int),
        vol.Optional(CONF_ALIAS): str,
    }
)


class EcoForestModbusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Ecoforest EcoGeo (Modbus)."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            framer = (
                FramerType.SOCKET
                if user_input[CONF_CONNECTION_TYPE] == CONNECTION_TYPE_TCP
                else FramerType.RTU
            )

            api = EcoGeoModbusApi(
                user_input[CONF_HOST],
                user_input[CONF_PORT],
                unit_id=user_input[CONF_UNIT_ID],
                framer=framer,
                address_offset=user_input.get(CONF_ADDRESS_OFFSET, DEFAULT_ADDRESS_OFFSET),
            )

            try:
                device = await api.get()
            except EcoforestModbusError:
                _LOGGER.exception("Could not read from heat pump over Modbus")
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                device_id = device.model_name
                title = f"{MANUFACTURER} {device.model_name} (Modbus)"

                if CONF_ALIAS in user_input and user_input[CONF_ALIAS]:
                    device_id = user_input[CONF_ALIAS]
                    title = f"{title} ({user_input[CONF_ALIAS]})"

                await self.async_set_unique_id(device_id)
                self._abort_if_unique_id_configured()

                return self.async_create_entry(title=title, data=user_input)
            finally:
                await api.close()

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )
