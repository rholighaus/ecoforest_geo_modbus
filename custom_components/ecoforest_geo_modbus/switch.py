"""Switch platform for Ecoforest EcoGeo (Modbus)."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ALIAS
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import MAPPING
from .const import DOMAIN
from .coordinator import EcoforestModbusCoordinator
from .entity import EcoforestEntity


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Ecoforest EcoGeo switch platform."""
    coordinator: EcoforestModbusCoordinator = hass.data[DOMAIN][config_entry.entry_id]

    device_alias = config_entry.data.get(CONF_ALIAS)
    entities = [
        EcoforestSwitchEntity(coordinator, key, definition, device_alias)
        for key, definition in MAPPING.items()
        if definition["entity_type"] == "switch"
    ]

    async_add_entities(entities)


class EcoforestSwitchEntity(EcoforestEntity, SwitchEntity):
    """Representation of an Ecoforest EcoGeo switch entity."""

    _platform_domain = "switch"

    entity_description: SwitchEntityDescription

    @property
    def is_on(self) -> bool:
        """Return the state of the switch."""
        return self.data.state[self.entity_description.key]

    async def async_turn_on(self) -> None:
        """Turn on the switch (writes a Modbus coil)."""
        await self.coordinator.api.turn_switch(self.entity_description.key, True)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self) -> None:
        """Turn off the switch (writes a Modbus coil)."""
        await self.coordinator.api.turn_switch(self.entity_description.key, False)
        await self.coordinator.async_request_refresh()
