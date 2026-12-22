"""Base Entity for Ecoforest EcoGeo (Modbus)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntityDescription, SensorStateClass
from homeassistant.const import UnitOfTemperature, UnitOfPower, UnitOfPressure
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import EcoforestModbusCoordinator
from .device import EcoGeoDevice

SENSOR_TYPES = {
    "temperature": {"class": SensorDeviceClass.TEMPERATURE, "unit": UnitOfTemperature.CELSIUS},
    "pressure": {"class": SensorDeviceClass.PRESSURE, "unit": UnitOfPressure.BAR},
    "power": {"class": SensorDeviceClass.POWER, "unit": UnitOfPower.WATT},
    "measurement": {"state_class": SensorStateClass.MEASUREMENT},
    "enum": {"class": SensorDeviceClass.ENUM},
    "text": {},
    "binary": {},
}


@dataclass(frozen=True, kw_only=True)
class EcoforestSensorEntityDescription(SensorEntityDescription):
    """Describes an Ecoforest EcoGeo sensor entity."""

    value_fn: Callable[[EcoGeoDevice], StateType] | None = None


class EcoforestEntity(CoordinatorEntity[EcoforestModbusCoordinator]):
    """Common Ecoforest EcoGeo entity using CoordinatorEntity.

    Deliberately mirrors bytestorm/ecoforest_ecogeo's entity.py so the
    generated unique_id / entity_id (``{device_id}_{key}``) is identical
    regardless of whether data comes in over HTTP or Modbus.
    """

    _attr_has_entity_name = True

    # Platform domain used for the entity_id prefix; each platform subclass
    # overrides it (switch, number, button, select). Home Assistant warns about,
    # and from 2027.5.0 will reject, an entity_id whose domain does not match
    # the platform it is created in.
    _platform_domain: str = "sensor"

    def __init__(
        self,
        coordinator: EcoforestModbusCoordinator,
        key: str,
        definition: dict[str, Any],
        device_alias: str | None,
    ) -> None:
        """Initialize device information."""

        # Keep the raw MAPPING definition around so platforms (e.g. number.py)
        # can read min/max/step without having to re-derive it.
        self._definition = definition

        if definition["entity_type"] in SENSOR_TYPES:
            sensor_type = SENSOR_TYPES[definition["entity_type"]]
            self.entity_description = EcoforestSensorEntityDescription(
                key=key,
                translation_key=key,
                native_unit_of_measurement=sensor_type.get("unit"),
                device_class=sensor_type.get("class"),
                state_class=sensor_type.get("state_class"),
            )
        else:
            self.entity_description = EcoforestSensorEntityDescription(
                key=key,
                translation_key=key,
            )

        device_id = coordinator.data.model_name if device_alias is None else device_alias
        device_name = MANUFACTURER if device_alias is None else device_alias

        entity_id_slug = f"{device_id}_{key}".lower()
        self._attr_unique_id = entity_id_slug
        self.entity_id = f"{self._platform_domain}.{entity_id_slug}"

        super().__init__(coordinator)

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=device_name,
            model=coordinator.data.model_name,
            manufacturer=MANUFACTURER,
        )

    @property
    def data(self) -> EcoGeoDevice:
        """Return the latest polled device state."""
        assert self.coordinator.data
        return self.coordinator.data
