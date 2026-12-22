"""Select platform for Ecoforest EcoGeo (Modbus)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity, SelectEntityDescription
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
    """Set up Ecoforest EcoGeo select platform."""
    coordinator: EcoforestModbusCoordinator = hass.data[DOMAIN][config_entry.entry_id]

    device_alias = config_entry.data.get(CONF_ALIAS)
    entities = [
        EcoforestSelectEntity(coordinator, key, definition, device_alias)
        for key, definition in MAPPING.items()
        if definition["entity_type"] == "select"
    ]

    async_add_entities(entities)


class EcoforestSelectEntity(EcoforestEntity, SelectEntity):
    """Representation of an Ecoforest EcoGeo settable enum register."""

    _platform_domain = "select"

    entity_description: SelectEntityDescription

    @property
    def _options_map(self) -> dict[int, str]:
        """Raw register value -> friendly label."""
        return self._definition["options"]

    @property
    def options(self) -> list[str]:
        """Return the list of selectable labels."""
        return list(self._options_map.values())

    @property
    def current_option(self) -> str | None:
        """Return the currently selected label."""
        raw_value = self.data.state[self.entity_description.key]
        return self._options_map.get(raw_value)

    async def async_select_option(self, option: str) -> None:
        """Write the new option (as a Modbus holding register)."""
        raw_value = next(
            value for value, label in self._options_map.items() if label == option
        )
        await self.coordinator.api.set_raw_value(self.entity_description.key, raw_value)
        await self.coordinator.async_request_refresh()
