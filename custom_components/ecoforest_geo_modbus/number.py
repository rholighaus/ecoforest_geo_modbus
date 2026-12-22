"""Number platform for Ecoforest EcoGeo (Modbus)."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberEntityDescription
from homeassistant.components.number.const import NumberMode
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
    """Set up Ecoforest EcoGeo number platform."""
    coordinator: EcoforestModbusCoordinator = hass.data[DOMAIN][config_entry.entry_id]

    device_alias = config_entry.data.get(CONF_ALIAS)
    entities = [
        EcoforestNumberEntity(coordinator, key, definition, device_alias)
        for key, definition in MAPPING.items()
        if definition.get("is_number")
    ]

    async_add_entities(entities)


class EcoforestNumberEntity(EcoforestEntity, NumberEntity):
    """Representation of an Ecoforest EcoGeo settable register."""

    _platform_domain = "number"

    entity_description: NumberEntityDescription

    @property
    def native_min_value(self) -> float:
        return self._definition.get("min", 0)

    @property
    def native_max_value(self) -> float:
        return self._definition.get("max", 100)

    @property
    def native_step(self) -> float:
        return self._definition.get("step", 0.1)

    @property
    def mode(self) -> NumberMode:
        return NumberMode.BOX

    @property
    def native_value(self) -> float:
        """Return the current value."""
        return self.data.state[self.entity_description.key]

    async def async_set_native_value(self, value: float) -> None:
        """Write the new value (as a Modbus holding register)."""
        await self.coordinator.api.set_numeric_value(self.entity_description.key, value)
        await self.coordinator.async_request_refresh()
