"""The Ecoforest EcoGeo Modbus coordinator."""

from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EcoforestModbusError, EcoGeoModbusApi
from .const import POLLING_INTERVAL
from .device import EcoGeoDevice

_LOGGER = logging.getLogger(__name__)


class EcoforestModbusCoordinator(DataUpdateCoordinator[EcoGeoDevice]):
    """DataUpdateCoordinator to poll the heat pump over Modbus."""

    def __init__(self, hass: HomeAssistant, api: EcoGeoModbusApi) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name="ecoforest_geo_modbus",
            update_interval=POLLING_INTERVAL,
        )
        self.api = api

    async def _async_update_data(self) -> EcoGeoDevice:
        try:
            data = await self.api.get()
        except EcoforestModbusError as err:
            raise UpdateFailed(f"Error communicating with heat pump over Modbus: {err}") from err

        _LOGGER.debug("Ecoforest Modbus data: %s", data)
        return data
