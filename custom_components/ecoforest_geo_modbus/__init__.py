"""The Ecoforest EcoGeo (Modbus) integration."""

from __future__ import annotations

import logging

from pymodbus import FramerType

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .api import EcoforestModbusError, EcoGeoModbusApi
from .const import (
    CONF_ADDRESS_OFFSET,
    CONF_CONNECTION_TYPE,
    CONF_UNIT_ID,
    CONNECTION_TYPE_TCP,
    DEFAULT_ADDRESS_OFFSET,
    DEFAULT_PORT,
    DEFAULT_UNIT_ID,
    DOMAIN,
)
from .coordinator import EcoforestModbusCoordinator

PLATFORMS = [Platform.SENSOR, Platform.SWITCH, Platform.NUMBER, Platform.BUTTON, Platform.SELECT]

_LOGGER = logging.getLogger(__name__)


def _build_api(entry: ConfigEntry) -> EcoGeoModbusApi:
    connection_type = entry.data.get(CONF_CONNECTION_TYPE, CONNECTION_TYPE_TCP)
    framer = FramerType.SOCKET if connection_type == CONNECTION_TYPE_TCP else FramerType.RTU

    return EcoGeoModbusApi(
        entry.data[CONF_HOST],
        entry.data.get(CONF_PORT, DEFAULT_PORT),
        unit_id=entry.data.get(CONF_UNIT_ID, DEFAULT_UNIT_ID),
        framer=framer,
        address_offset=entry.data.get(CONF_ADDRESS_OFFSET, DEFAULT_ADDRESS_OFFSET),
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Ecoforest EcoGeo (Modbus) from a config entry."""

    api = _build_api(entry)

    try:
        device = await api.get()
        _LOGGER.debug("Ecoforest Modbus: %s", device)
    except EcoforestModbusError as err:
        await api.close()
        raise ConfigEntryNotReady(f"Unable to reach heat pump over Modbus: {err}") from err

    coordinator = EcoforestModbusCoordinator(hass, api)

    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        coordinator: EcoforestModbusCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.api.close()

    return unload_ok
