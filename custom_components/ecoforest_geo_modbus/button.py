"""Button platform for Ecoforest EcoGeo (Modbus)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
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
    """Set up Ecoforest EcoGeo button platform."""
    coordinator: EcoforestModbusCoordinator = hass.data[DOMAIN][config_entry.entry_id]

    device_alias = config_entry.data.get(CONF_ALIAS)
    entities = [
        EcoforestButtonEntity(coordinator, key, definition, device_alias)
        for key, definition in MAPPING.items()
        if definition["entity_type"] == "button"
    ]

    async_add_entities(entities)


class EcoforestButtonEntity(EcoforestEntity, ButtonEntity):
    """Representation of an Ecoforest EcoGeo button entity (a momentary coil write)."""

    _platform_domain = "button"

    entity_description: ButtonEntityDescription

    async def async_press(self) -> None:
        """Handle the button press by pulsing the underlying coil on."""
        await self.coordinator.api.turn_switch(self.entity_description.key, True)
        await self.coordinator.async_request_refresh()
