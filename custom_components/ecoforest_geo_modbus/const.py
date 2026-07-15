"""Constants for the Ecoforest EcoGeo Modbus integration."""

from datetime import timedelta

DOMAIN = "ecoforest_geo_modbus"
MANUFACTURER = "Ecoforest"

POLLING_INTERVAL = timedelta(seconds=30)

CONF_UNIT_ID = "unit_id"
CONF_CONNECTION_TYPE = "connection_type"
CONF_ADDRESS_OFFSET = "address_offset"

CONNECTION_TYPE_TCP = "tcp"
CONNECTION_TYPE_RTU_OVER_TCP = "rtuovertcp"
CONNECTION_TYPES = [CONNECTION_TYPE_RTU_OVER_TCP, CONNECTION_TYPE_TCP]

DEFAULT_PORT = 502
# Confirmed by multiple real-world reports (Home Assistant community thread
# "Controlling Ecoforest heatpumps via Modbus") wiring directly into the
# heat pump's BMS2 RS485 port: the controller responds on slave/unit ID 17.
DEFAULT_UNIT_ID = 17
DEFAULT_ADDRESS_OFFSET = 0
