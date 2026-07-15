"""Data model for an Ecoforest EcoGeo device.

Unchanged from bytestorm/ecoforest_ecogeo's overrides/device.py so that
downstream code (entity.py, sensor.py, switch.py, number.py, button.py)
does not need to care whether the data came from the HTTP CGI transport
or, as here, Modbus.
"""

from dataclasses import dataclass


@dataclass
class EcoGeoDevice:
    is_supported: bool
    model_name: str

    state: dict[str, any] | None = None

    @classmethod
    def build(cls, model_name: str, data: dict[str, any]):
        return EcoGeoDevice(
            is_supported=True,
            model_name=model_name,
            state=data,
        )
