"""Support for Ecoforest EcoGeo (Modbus) sensors."""

from __future__ import annotations

import logging

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ALIAS
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType

from .api import MAPPING
from .const import DOMAIN
from .coordinator import EcoforestModbusCoordinator
from .entity import SENSOR_TYPES, EcoforestEntity, EcoforestSensorEntityDescription

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, config_entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the Ecoforest EcoGeo sensor platform."""
    coordinator: EcoforestModbusCoordinator = hass.data[DOMAIN][config_entry.entry_id]

    device_alias = config_entry.data.get(CONF_ALIAS)
    entities = [
        EcoforestSensor(coordinator, key, definition, device_alias)
        for key, definition in MAPPING.items()
        if definition["entity_type"] in SENSOR_TYPES and not definition.get("is_number")
    ]

    async_add_entities(entities)


class EcoforestSensor(SensorEntity, EcoforestEntity):
    """Representation of an Ecoforest EcoGeo sensor."""

    _platform_domain = "sensor"

    entity_description: EcoforestSensorEntityDescription

    @property
    def native_value(self) -> StateType:
        """Return the state of the sensor."""
        if self.entity_description.value_fn is not None:
            return self.entity_description.value_fn(self.data)

        return self.data.state[self.entity_description.key]
