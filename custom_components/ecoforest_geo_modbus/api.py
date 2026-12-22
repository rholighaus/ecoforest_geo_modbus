"""Modbus TCP client for Ecoforest EcoGeo heat pumps.

This is a drop-in replacement for bytestorm/ecoforest_ecogeo's
overrides/api.py (EcoGeoApi), which talks to the heat pump through the
Easynet gateway's HTTP CGI endpoint. Here we instead talk real Modbus
(TCP, or RTU-over-TCP via a serial<->Ethernet gateway wired to the heat
pump's RS485 BMS bus) using the same "BMS Address" register/coil map
published by Ecoforest (see Registers.csv in that repo).

MAPPING below is intentionally identical (same keys, same addresses, same
scaling) to the upstream integration so that entities keep the same
unique_id / entity_id (e.g. sensor.<alias>_power_electric), and any
existing dashboards or automations keep working unchanged.

Known assumptions (see README for how to verify / adjust these):
  - "Analog" and "Integer" BMS registers are read/written as standard
    Modbus Holding Registers (function codes 3/6), which is the common
    convention for Carel pCO-based BMS Modbus gateways.
  - "Coil" BMS addresses map 1:1 to Modbus coils (function codes 1/5).
  - BMS address == Modbus address (no offset). If your gateway is
    0-based/1-based differently, set an address offset in the integration
    options.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import string
from typing import Any

from pymodbus import FramerType
from pymodbus.client import AsyncModbusTcpClient
from pymodbus.exceptions import ModbusException

from .device import EcoGeoDevice

_LOGGER = logging.getLogger(__name__)

MODEL_ADDRESS = 5323
MODEL_LENGTH = 6


class EcoforestModbusError(Exception):
    """Generic error talking to the heat pump over Modbus."""


class EcoforestModbusConnectionError(EcoforestModbusError):
    """Raised when the Modbus TCP/RTU-over-TCP gateway can't be reached."""


class DataTypes:
    Register = 1
    Coil = 2


# Batched read requests, mirroring the ranges the upstream HTTP integration
# uses, just issued as Modbus "read holding registers" / "read coils" calls
# instead of HTTP CGI calls. Keeping requests batched (rather than one
# register at a time) matters a lot on Modbus: this heat pump's registers
# are addressed and read/written in ranges, and issuing ~30 individual
# Modbus transactions every poll would be slow and hammer the RS485 bus.
REQUESTS = {
    DataTypes.Coil: [
        {"address": 1, "length": 41},
        {"address": 57, "length": 27},
        {"address": 105, "length": 3},
        # Active Demand status coils (206-211) — not documented in Ecoforest's
        # own Modbus/BMS manual, only present in Registers.csv, so treat as
        # unverified until confirmed against real behaviour.
        {"address": 206, "length": 6},
        {"address": 212, "length": 15},
    ],
    DataTypes.Register: [
        {"address": 1, "length": 31},
        # Heating curve points 34-37 (DG1 / SG2). NOT in Ecoforest's official
        # Modbus guide: they come only from Registers.csv (and bp-ouhaha's ESPHome
        # list for 34-36, "undocumented, range guessed"). Read-only, verify on the panel.
        {"address": 34, "length": 4},
        {"address": 59, "length": 1},
        {"address": 5024, "length": 1},  # Heatpump Program Mode (Winter/Summer/Auto/Mixed/Remote)
        # Heating group curve offset "+/-" selector for DG1 (5140) and SG2 (5141).
        # Same caveat: unofficial, read-only until confirmed on the panel.
        {"address": 5140, "length": 2},
        {"address": 194, "length": 8},
        {"address": 5066, "length": 18},
        {"address": 5185, "length": 1},
        # BUS demand indicators (read-only here; the write side of these,
        # register 5221 "Working program by BUS" and coil 53 "on/off control
        # by BUS", are deliberately not wired up — enabling those hands full
        # control to the BMS port and the heat pump stops responding to its
        # normal external thermostat inputs).
        {"address": 5222, "length": 6},
        # Active Demand Zone 1-4 — same "not in Ecoforest's own Modbus docs"
        # caveat as the coils above.
        {"address": 5271, "length": 4},
        {"address": MODEL_ADDRESS, "length": MODEL_LENGTH},
    ],
}


def _get_alarm(data: dict[str, Any], raw_data: dict[int, dict[int, Any]]) -> int:
    """Return the BMS coil address of the first active alarm, or 0."""
    alarm_registers = [
        1,  # Clock Board fault or not connected
        2,  # Extended memory fault
        3,  # Low outdoor temp. & Low ground temp.
        7,  # AI3 Probe failure. Compressor discharge pressure
        8,  # AI4 Probe failure. Brine outlet temperature
        9,  # AI5 Probe failure. Brine return temperature
        10,  # AI6 Probe failure. Brine circuit pressure
        11,  # AI7 Probe failure. Heating outlet temperature
        12,  # AI8 Probe failure. Heating inlet temperature
        13,  # AI9 Probe failure. Heating circuit pressure
        14,  # AI10 Probe failure. Tank temperature 1 (DHW)
        15,  # AI11 Probe failure. Outdoor temperature probe
        16,  # AI12 Probe fault
        17,  # Low brine inlet temperature
        18,  # High discharge pressure
        19,  # High discharge temperature
        20,  # Inverter temperature
        21,  # Low brine outlet temperature
        24,  # Ecogeo internal probes fault
        25,  # Low pressure brine circuit
        26,  # Low pressure Heating circuit
        33,  # Evaporation temperature
        34,  # Low suction pressure
        36,  # AI2 Probe failure Compressor suction Pressure
        37,  # AI1 Probe failure. Compressor suction temperature
        38,  # Low superheat (lowSH)
        39,  # Low evaporation temperature (LOP)
        40,  # High evaporation temperature (MOP)
        41,  # Low suction temperature
        212,  # Inverter comms fault
        213,  # High brine temperature
        214,  # pCOe AI13 probe disconnected/broken
        215,  # pCOe AI14 probe disconnected/broken
        216,  # pCOe AI15 probe disconnected/broken
        217,  # pCOe AI16 probe disconnected/broken
        218,  # pCOe offline
        219,  # th-T 1 Error (thermostat for DG1)
        220,  # th-T 1 offline (thermostat for DG1)
        221,  # th-T 2 Error (thermostat for SG2)
        222,  # th-T 2 offline (thermostat for SG2)
        223,  # th-T 3 Error (thermostat for SG3)
        224,  # th-T 3 offline (thermostat for SG3)
        225,  # th-T 4 Error (thermostat for SG4)
        226,  # th-T 4 offline (thermostat for SG4)
    ]

    for address in alarm_registers:
        if not raw_data[DataTypes.Coil].get(address):
            continue
        return address

    return 0


# Human-readable text for each alarm coil, keyed the same way as the
# alarm_registers list in _get_alarm() above.
ALARM_DESCRIPTIONS: dict[int, str] = {
    1: "Clock board fault or not connected",
    2: "Extended memory fault",
    3: "Low outdoor temperature & low ground temperature",
    7: "AI3 probe failure: compressor discharge pressure",
    8: "AI4 probe failure: brine outlet temperature",
    9: "AI5 probe failure: brine return temperature",
    10: "AI6 probe failure: brine circuit pressure",
    11: "AI7 probe failure: heating outlet temperature",
    12: "AI8 probe failure: heating inlet temperature",
    13: "AI9 probe failure: heating circuit pressure",
    14: "AI10 probe failure: tank temperature 1 (DHW)",
    15: "AI11 probe failure: outdoor temperature probe",
    16: "AI12 probe fault",
    17: "Low brine inlet temperature",
    18: "High discharge pressure",
    19: "High discharge temperature",
    20: "Inverter temperature",
    21: "Low brine outlet temperature",
    24: "Ecogeo internal probes fault",
    25: "Low pressure brine circuit",
    26: "Low pressure heating circuit",
    33: "Evaporation temperature",
    34: "Low suction pressure",
    36: "AI2 probe failure: compressor suction pressure",
    37: "AI1 probe failure: compressor suction temperature",
    38: "Low superheat (lowSH)",
    39: "Low evaporation temperature (LOP)",
    40: "High evaporation temperature (MOP)",
    41: "Low suction temperature",
    212: "Inverter comms fault",
    213: "High brine temperature",
    214: "pCOe AI13 probe disconnected or broken",
    215: "pCOe AI14 probe disconnected or broken",
    216: "pCOe AI15 probe disconnected or broken",
    217: "pCOe AI16 probe disconnected or broken",
    218: "pCOe offline",
    219: "th-T 1 error (thermostat for DG1)",
    220: "th-T 1 offline (thermostat for DG1)",
    221: "th-T 2 error (thermostat for SG2)",
    222: "th-T 2 offline (thermostat for SG2)",
    223: "th-T 3 error (thermostat for SG3)",
    224: "th-T 3 offline (thermostat for SG3)",
    225: "th-T 4 error (thermostat for SG4)",
    226: "th-T 4 offline (thermostat for SG4)",
}


def _get_alarm_message(data: dict[str, Any], raw_data: dict[int, dict[int, Any]]) -> str:
    """Return a human-readable description of the first active alarm, or 'No alarm'."""
    address = _get_alarm(data, raw_data)
    if not address:
        return "No alarm"
    return ALARM_DESCRIPTIONS.get(address, f"Unknown alarm (coil {address})")


# Register 5024, "Heatpump Program Mode". 0/1/2 are documented by Ecoforest;
# 3 and 4 are only named ("Mixed"/"Remote") with no further explanation, so
# their labels say so rather than implying confirmed behaviour.
MODE_OPTIONS: dict[int, str] = {
    0: "Winter",
    1: "Summer",
    2: "Auto",
    3: "Mixed (3, unverified)",
    4: "Remote (4, unverified)",
}

# Register 5140, "Heating group DG1 heat curve +/-" (user-menu selector). Not in
# Ecoforest's official Modbus guide; the raw 0..4 -> -4..+4 mapping is inferred
# from Registers.csv and was confirmed on the HP1 panel (raw tracked the panel
# setting 2 -> 4 -> 3 -> 2). Only these five raw values can ever be written.
CURVE_OFFSET_OPTIONS: dict[int, str] = {
    0: "-4 °C",
    1: "-2 °C",
    2: "0 °C",
    3: "+2 °C",
    4: "+4 °C",
}


MAPPING: dict[str, dict[str, Any]] = {
    "t_heating": {"data_type": DataTypes.Register, "type": "float", "address": 200, "entity_type": "temperature"},
    "t_cooling": {"data_type": DataTypes.Register, "type": "float", "address": 201, "entity_type": "temperature"},
    "t_dhw": {"data_type": DataTypes.Register, "type": "float", "address": 8, "entity_type": "temperature"},
    "t_dg1_h": {"data_type": DataTypes.Register, "type": "float", "address": 3, "entity_type": "temperature"},
    "t_dg1_c": {"data_type": DataTypes.Register, "type": "float", "address": 197, "entity_type": "temperature"},
    "t_sg2": {"data_type": DataTypes.Register, "type": "float", "address": 194, "entity_type": "temperature"},
    "t_sg3": {"data_type": DataTypes.Register, "type": "float", "address": 195, "entity_type": "temperature"},
    "t_sg4": {"data_type": DataTypes.Register, "type": "float", "address": 196, "entity_type": "temperature"},
    "t_outdoor": {"data_type": DataTypes.Register, "type": "float", "address": 11, "entity_type": "temperature"},
    "power_heating": {"data_type": DataTypes.Register, "type": "int", "address": 5083, "entity_type": "power"},
    "power_cooling": {"data_type": DataTypes.Register, "type": "int", "address": 5185, "entity_type": "power"},
    "power_electric": {"data_type": DataTypes.Register, "type": "int", "address": 5082, "entity_type": "power"},
    "power_output": {
        "data_type": DataTypes.Register,
        "type": "custom",
        "entity_type": "power",
        "value_fn": lambda data, raw: data["power_cooling"] + data["power_heating"],
    },
    "t_brine_in": {"data_type": DataTypes.Register, "type": "float", "address": 2, "entity_type": "temperature"},
    "t_brine_out": {"data_type": DataTypes.Register, "type": "float", "address": 1, "entity_type": "temperature"},
    "p_brine": {"data_type": DataTypes.Register, "type": "float", "address": 13, "entity_type": "pressure"},
    "p_output": {"data_type": DataTypes.Register, "type": "float", "address": 14, "entity_type": "pressure"},
    "cop": {"data_type": DataTypes.Register, "type": "float", "address": 30, "entity_type": "measurement"},
    "pf": {"data_type": DataTypes.Register, "type": "float", "address": 31, "entity_type": "measurement"},
    "switch_heating": {"data_type": DataTypes.Coil, "type": "boolean", "address": 105, "entity_type": "switch"},
    "switch_cooling": {"data_type": DataTypes.Coil, "type": "boolean", "address": 107, "entity_type": "switch"},
    "switch_dhw": {"data_type": DataTypes.Coil, "type": "boolean", "address": 106, "entity_type": "switch"},
    "switch_dg1_output": {"data_type": DataTypes.Coil, "type": "boolean", "address": 60, "entity_type": "switch"},
    "switch_sg2_output": {"data_type": DataTypes.Coil, "type": "boolean", "address": 57, "entity_type": "switch"},
    "switch_pool_output": {"data_type": DataTypes.Coil, "type": "boolean", "address": 65, "entity_type": "switch"},
    "switch_pool_device_output": {"data_type": DataTypes.Coil, "type": "boolean", "address": 61, "entity_type": "switch"},
    "button_reset_alarms": {"data_type": DataTypes.Coil, "type": "boolean", "address": 83, "entity_type": "button"},
    "number_dhw_setpoint": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 17,
        "entity_type": "temperature",
        "is_number": True,
        "min": 0,
        "max": 65,
        "step": 0.1,
    },
    "number_dhw_dt_start": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 15,
        "entity_type": "temperature",
        "is_number": True,
        "min": 2,
        "max": 25,
        "step": 0.1,
    },
    "number_dhw_htr_set": {
        "data_type": DataTypes.Register,
        "type": "float",
        "address": 59,
        "entity_type": "temperature",
        "is_number": True,
        "min": 0,
        "max": 70,
        "step": 0.1,
    },
    "alarm": {
        "data_type": DataTypes.Coil,
        "type": "custom",
        "entity_type": "enum",
        "value_fn": lambda data, raw_data: _get_alarm(data, raw_data),
    },
    "alarm_message": {
        "data_type": DataTypes.Coil,
        "type": "custom",
        "entity_type": "text",
        "value_fn": lambda data, raw_data: _get_alarm_message(data, raw_data),
    },
    # Read-only. These mirror the heat pump's internal demand state per zone
    # when operating normally; they don't require (and don't enable) BUS
    # control mode. See the note on REQUESTS above re: what's deliberately
    # left out.
    "bus_dhw_demand": {"data_type": DataTypes.Register, "type": "int", "address": 5222, "entity_type": "measurement"},
    "bus_pool_demand": {"data_type": DataTypes.Register, "type": "int", "address": 5223, "entity_type": "measurement"},
    "bus_dg1_demand": {"data_type": DataTypes.Register, "type": "int", "address": 5224, "entity_type": "measurement"},
    "bus_sg2_demand": {"data_type": DataTypes.Register, "type": "int", "address": 5225, "entity_type": "measurement"},
    "bus_sg3_demand": {"data_type": DataTypes.Register, "type": "int", "address": 5226, "entity_type": "measurement"},
    "bus_sg4_demand": {"data_type": DataTypes.Register, "type": "int", "address": 5227, "entity_type": "measurement"},
    # Active Demand status — not in Ecoforest's own Modbus/BMS documentation,
    # only in Registers.csv. Unlike the BUS demand block above, these read as
    # general "is this currently demanded" status rather than a BUS-mode
    # command channel, so they're expected to reflect real state regardless
    # of control source. Unverified against hardware — monitor and prune
    # whichever set (this one or bus_*_demand above) turns out to be inert.
    "active_demand_heating": {"data_type": DataTypes.Coil, "type": "boolean", "address": 206, "entity_type": "binary"},
    "active_demand_cooling": {"data_type": DataTypes.Coil, "type": "boolean", "address": 207, "entity_type": "binary"},
    "active_demand_dhw": {"data_type": DataTypes.Coil, "type": "boolean", "address": 208, "entity_type": "binary"},
    "active_demand_pool": {"data_type": DataTypes.Coil, "type": "boolean", "address": 209, "entity_type": "binary"},
    "active_demand_htr": {"data_type": DataTypes.Coil, "type": "boolean", "address": 210, "entity_type": "binary"},
    "active_demand_dhw_recirculation": {"data_type": DataTypes.Coil, "type": "boolean", "address": 211, "entity_type": "binary"},
    "active_demand_zone_1": {"data_type": DataTypes.Register, "type": "int", "address": 5271, "entity_type": "measurement"},
    "active_demand_zone_2": {"data_type": DataTypes.Register, "type": "int", "address": 5272, "entity_type": "measurement"},
    "active_demand_zone_3": {"data_type": DataTypes.Register, "type": "int", "address": 5273, "entity_type": "measurement"},
    "active_demand_zone_4": {"data_type": DataTypes.Register, "type": "int", "address": 5274, "entity_type": "measurement"},
    "program_mode": {
        "data_type": DataTypes.Register,
        "type": "int",
        "address": 5024,
        "entity_type": "select",
        "options": MODE_OPTIONS,
    },
    # ---- Heating curve (read-only; unofficial registers, see REQUESTS) ----
    # Labels follow Registers.csv. Another community mapping reads 34-36 as
    # room T / design outdoor T / flow T at that outdoor T, so compare with the
    # panel before relying on the names.
    "dg1_curve_supply_bottom": {"data_type": DataTypes.Register, "type": "float", "address": 34, "entity_type": "temperature"},
    "dg1_curve_outdoor_bottom": {"data_type": DataTypes.Register, "type": "float", "address": 35, "entity_type": "temperature"},
    "dg1_curve_supply_top": {"data_type": DataTypes.Register, "type": "float", "address": 36, "entity_type": "temperature"},
    "sg2_curve_supply_top": {"data_type": DataTypes.Register, "type": "float", "address": 37, "entity_type": "temperature"},
    # Curve offset selector, raw 0..4 = -4, -2, 0, +2, +4 K (inferred; the CSV
    # lists "0" twice, so the mapping is unconfirmed until checked on the panel).
    "dg1_curve_offset_raw": {"data_type": DataTypes.Register, "type": "int", "address": 5140, "entity_type": "measurement"},
    "sg2_curve_offset_raw": {"data_type": DataTypes.Register, "type": "int", "address": 5141, "entity_type": "measurement"},
    # Writable DG1 curve offset (select). DG1 is the unmixed circuit, so on the
    # master heat pump its curve sets the compressor flow temperature for all
    # circuits. On a slave heat pump the master's setting governs, so use this
    # entity on the master only. SG2's offset (5141) stays read-only.
    "dg1_curve_offset": {
        "data_type": DataTypes.Register,
        "type": "int",
        "address": 5140,
        "entity_type": "select",
        "options": CURVE_OFFSET_OPTIONS,
    },
    # Derived offsets in K. Keys end in _c to stay distinct from the select above.
    "dg1_curve_offset_c": {
        "data_type": DataTypes.Register,
        "type": "custom",
        "entity_type": "temperature",
        "value_fn": lambda data, raw: _curve_offset(data["dg1_curve_offset_raw"]),
    },
    "sg2_curve_offset_c": {
        "data_type": DataTypes.Register,
        "type": "custom",
        "entity_type": "temperature",
        "value_fn": lambda data, raw: _curve_offset(data["sg2_curve_offset_raw"]),
    },
}


def _curve_offset(raw_value: int) -> int | None:
    """Raw offset selector (0..4) -> offset in K (-4, -2, 0, +2, +4); None if out of range."""
    return raw_value * 2 - 4 if 0 <= raw_value <= 4 else None


def _to_signed(value: int) -> int:
    """Convert a raw 16-bit Modbus register value to signed.

    Matches the threshold used by the upstream HTTP integration exactly
    (0..32768 => positive, 32769..65535 => negative) rather than the
    textbook two's-complement split at 32767/32768, so numeric values
    behave identically to the integration you're replacing.
    """
    return value if value <= 32768 else value - 65536


def _to_raw(value: float) -> int:
    """Convert a (possibly scaled x10) signed value back to a raw uint16 for writes."""
    raw = int(round(value))
    if raw < 0:
        raw += 65536
    return raw


class EcoGeoModbusApi:
    """Talks to an Ecoforest EcoGeo heat pump over Modbus."""

    def __init__(
        self,
        host: str,
        port: int,
        unit_id: int = 1,
        framer: FramerType = FramerType.RTU,
        address_offset: int = 0,
        timeout: float = 5,
    ) -> None:
        self._host = host
        self._port = port
        self._unit_id = unit_id
        self._address_offset = address_offset
        self._client = AsyncModbusTcpClient(host, port=port, framer=framer, timeout=timeout)
        self._lock = asyncio.Lock()

    async def connect(self) -> None:
        if not self._client.connected:
            await self._client.connect()
        if not self._client.connected:
            raise EcoforestModbusConnectionError(
                f"Unable to connect to Modbus gateway at {self._host}:{self._port}"
            )

    async def close(self) -> None:
        self._client.close()

    async def _call(self, method_name: str, *args: Any, **kwargs: Any) -> Any:
        """Call a pymodbus client method, coping with the slave/device_id kwarg rename."""
        method = getattr(self._client, method_name)
        params = inspect.signature(method).parameters
        kwargs["device_id" if "device_id" in params else "slave"] = self._unit_id

        try:
            result = await method(*args, **kwargs)
        except ModbusException as err:
            raise EcoforestModbusConnectionError(
                f"Modbus communication error calling {method_name}{args}: {err}"
            ) from err

        if result.isError():
            raise EcoforestModbusError(f"Modbus device returned an error for {method_name}{args}: {result}")

        return result

    async def _read_registers(self, address: int, length: int) -> list[int]:
        async with self._lock:
            result = await self._call("read_holding_registers", address + self._address_offset, count=length)
        return result.registers

    async def _read_coils(self, address: int, length: int) -> list[bool]:
        async with self._lock:
            result = await self._call("read_coils", address + self._address_offset, count=length)
        return list(result.bits[:length])

    async def _write_register(self, address: int, value: int) -> None:
        async with self._lock:
            await self._call("write_register", address + self._address_offset, value)

    async def _write_coil(self, address: int, value: bool) -> None:
        async with self._lock:
            await self._call("write_coil", address + self._address_offset, value)

    async def get(self) -> EcoGeoDevice:
        """Poll all mapped registers/coils and return the decoded device state."""
        await self.connect()

        raw: dict[int, dict[int, Any]] = {DataTypes.Coil: {}, DataTypes.Register: {}}

        for request in REQUESTS[DataTypes.Coil]:
            bits = await self._read_coils(request["address"], request["length"])
            for offset, bit in enumerate(bits):
                raw[DataTypes.Coil][request["address"] + offset] = bit

        for request in REQUESTS[DataTypes.Register]:
            registers = await self._read_registers(request["address"], request["length"])
            for offset, register in enumerate(registers):
                raw[DataTypes.Register][request["address"] + offset] = register

        device_info: dict[str, Any] = {}
        for name, definition in MAPPING.items():
            data_type = definition.get("data_type")
            match definition["type"]:
                case "int":
                    value = _to_signed(raw[data_type][definition["address"]])
                case "float":
                    value = _to_signed(raw[data_type][definition["address"]]) / 10
                case "boolean":
                    value = bool(raw[data_type][definition["address"]])
                case "custom":
                    continue
                case _:
                    _LOGGER.error("Unknown entity type for %s", name)
                    continue
            device_info[name] = value

        for name, definition in MAPPING.items():
            if definition["entity_type"] == "temperature" and device_info.get(name) == -999.9:
                device_info[name] = None

            if definition["type"] != "custom":
                continue
            device_info[name] = definition["value_fn"](device_info, raw)

        model_name = self._parse_model_name(raw)

        _LOGGER.debug("Ecoforest Modbus device_info: %s", device_info)

        return EcoGeoDevice.build(model_name, device_info)

    def _parse_model_name(self, raw: dict[int, dict[int, Any]]) -> str:
        model_dictionary = ["--"] + list(string.digits) + list(string.ascii_uppercase)
        result = ""
        for address in range(MODEL_ADDRESS, MODEL_ADDRESS + MODEL_LENGTH):
            index = _to_signed(raw[DataTypes.Register][address])
            result += model_dictionary[index] if 0 <= index < len(model_dictionary) else "?"
        return result

    async def turn_switch(self, name: str, on: bool = False) -> EcoGeoDevice:
        if name not in MAPPING:
            raise EcoforestModbusError(f"Unknown switch/button entity: {name}")

        definition = MAPPING[name]
        await self._write_coil(definition["address"], bool(on))
        return await self.get()

    async def set_numeric_value(self, name: str, value: float) -> EcoGeoDevice:
        if name not in MAPPING:
            raise EcoforestModbusError(f"Unknown number entity: {name}")

        definition = MAPPING[name]
        raw_value = _to_raw(value * 10)
        await self._write_register(definition["address"], raw_value)
        return await self.get()

    async def set_raw_value(self, name: str, value: int) -> EcoGeoDevice:
        """Write an unscaled integer to a register (e.g. an enum/mode register).

        Unlike set_numeric_value(), this does not apply the x10 scaling used
        by the "float"-typed temperature/pressure registers — for plain
        integer registers like program_mode (0-4) the raw value is the value.
        """
        if name not in MAPPING:
            raise EcoforestModbusError(f"Unknown register entity: {name}")

        definition = MAPPING[name]
        # Only select entities are writable here, and only with one of their
        # declared option values (e.g. 0-4 for the curve offset): nothing else
        # ever reaches the heat pump.
        if definition["entity_type"] != "select":
            raise EcoforestModbusError(f"{name} is not a writable select entity")
        if value not in definition["options"]:
            raise EcoforestModbusError(
                f"{value} is not a valid value for {name} (allowed: {sorted(definition['options'])})"
            )
        await self._write_register(definition["address"], _to_raw(value))
        return await self.get()
