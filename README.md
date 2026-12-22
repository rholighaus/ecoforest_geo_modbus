# Ecoforest EcoGeo (Modbus)

A Home Assistant custom integration for Ecoforest EcoGeo heat pumps that talks
**real Modbus** (TCP, or RTU-over-TCP via a serial↔Ethernet gateway) instead
of the Easynet HTTP CGI interface used by
[bytestorm/ecoforest_ecogeo](https://github.com/bytestorm/ecoforest_ecogeo).

It exposes the **same entities** (same keys, same `unique_id` /
`entity_id` scheme) as that integration, so if you're replacing it, your
existing dashboard cards and automations keep working as long as you use the
same alias.

## Why this exists

The Easynet WiFi gateway's HTTP interface is what bytestorm's integration
polls. It's convenient but, per your own experience, flaky over WiFi. The
heat pump's controller (a Carel pCO board) also exposes the same register map
over an RS485 "BMS" Modbus interface — that's what `Registers.csv` in the
bytestorm repo actually documents (it's Ecoforest's official BMS/Modbus
register list). If you wire that RS485 bus to a Modbus TCP or RTU-over-TCP
gateway (e.g. an Elfin EW11, USR-W610, Waveshare RS485-to-ETH, or similar),
this integration talks to it directly — no WiFi, no HTTP, no CGI.

## Installation

1. Copy the `custom_components/ecoforest_geo_modbus` folder into your Home
   Assistant `config/custom_components/` directory (or add this as a HACS
   custom repository, category "Integration").
2. Restart Home Assistant.
3. Settings → Devices & Services → Add Integration → search for
   "Ecoforest EcoGeo (Modbus)".
4. Fill in the gateway's host/IP, port (default 502), connection type, unit
   ID, and optionally an alias (use the **same alias** you used in the HTTP
   integration, e.g. `ebfhbb`, if you want entity IDs to match exactly).

## Wiring

Wire into the heat pump controller's dedicated **BMS2** RS485 port (A/B, or
D+/D-, plus GND) — this is a separate physical connector from the Easynet
module, so you don't need to remove Easynet to add this. On the controller,
make sure the BMS2 port is enabled and set to:

- Baudrate: `19200`
- Data bits: `8`
- Parity: `None`
- Stop bits: `2`

Your Modbus gateway's serial side needs to match those same settings —
this is configured on the gateway itself (e.g. via its own web UI), not in
Home Assistant. Most cheap RS485↔Ethernet dongles default to a
**transparent serial bridge** mode — they just forward raw bytes over a TCP
socket without adding a Modbus MBAP header. For those, pick **"RTU over
TCP"** as the connection type (the default in the config flow). If your
gateway does real protocol translation (Modbus TCP client on the network
side, RTU on the serial side — e.g. a Protoss PE11 configured as "TCP
server"), pick **"TCP (native)"** instead.

Modbus RTU only supports one bus master. If reads fail or stay at zero,
check that nothing else (an existing thermostat, another integration, a
second serial adapter) is also polling the same RS485 line.

## Verified against real-world reports

The register map, function codes, and addressing below have been
cross-checked against a [Home Assistant community thread](https://community.home-assistant.io/t/controlling-ecoforest-heatpumps-via-modbus/309968)
where several people have real Ecoforest EcoGeo heat pumps running over
Modbus RTU on the BMS2 port, with working YAML configs to compare against
(not just documentation):

- **Slave/unit ID 17** — every working config in that thread uses this.
  It's now the default here.
- **No register offset** — their `address: 11`/`8`/`13`/`5082`/`5083`/`5185`
  (outdoor temp, DHW temp, brine pressure, electric/heating/cooling power)
  and `address: 127`/`128` (Summer/Winter coils) match `Registers.csv`'s
  BMS Address column exactly, confirming BMS address == Modbus address.
- **Holding registers for Analog/Integer, coils for Coil-type** — their
  temperature/power sensors use HA's default `register_type` (holding);
  their alarm/Summer/Winter sensors are `binary_sensor`s (default type
  `coil`). This matches this integration's FC3/FC1 split.
- **Scaling** — `/10` on temperatures and pressures, raw integer (no
  scaling) on the power registers — matches this integration's `"float"`
  vs `"int"` MAPPING types exactly.

**A note on the "+5001" offset mentioned in that thread:** further down the
thread, `NielsS` shares a raw register list from his importer where
"Integer"-type registers are listed as short numbers (e.g. `81` for power
consumption) that need `+5001` added to get the real Modbus address
(`5082`). That offset is **already applied** in `Registers.csv` (and
therefore in this integration's `MAPPING`) — its Integer addresses are
already given in the 5000+ range (`5002`, `5082`, `5083`, `5185`, `5221`,
`5281`, `5285`, ...), matching NielsS's own *working* YAML config
address-for-address. Don't add another +5001 on top; that would double the
offset and break reads. "Analog" and "Coil" addresses aren't offset at all,
in either list.

One thing that thread *doesn't* cover: the specific per-fault alarm coils
and the `is_number` min/max/step values, since nobody there wired those up
via the HTTP integration's exact register set. Those still come from
`Registers.csv` / bytestorm's source directly and haven't been independently
verified against hardware — worth keeping an eye on once you're up and
running.

## Things you may still need to tune

- **Register offset.** Defaults to `0` (confirmed correct above), but
  there's a config flow field for `-1`/`+1` if your specific gateway numbers
  things differently.
- **Unit/slave ID.** Defaults to `17` (confirmed above), but is
  configurable in case your installation differs.

If the config flow fails, check the Home Assistant log — it will show the
underlying Modbus exception.

## What's included

Same ~30 entities as bytestorm's integration: heating/cooling/DHW/outdoor/
brine temperatures, electric/heating/cooling/output power, brine/output
pressure, COP, PF, 7 switches, 3 numbers (DHW setpoint, DHW ΔT start, DHW
HTR set), an alarm sensor, a "reset alarms" button, and model-name decoding.

One deliberate fix versus the upstream repo: the `number` entities now use
the actual per-entity min/max/step from the register map (e.g. DHW setpoint
0–65°C) instead of a hardcoded 0–1000 range that ignored those values.

v0.7.0 adds a writable **DG1 curve offset** select (−4, −2, 0, +2, +4 °C,
register 5140; only those five values can be written). DG1 is the unmixed
circuit, so on the master heat pump its curve sets the compressor flow
temperature for all circuits. On a slave heat pump the master's setting
governs: use the select on the master only and disable it on the slave. SG2's
offset stays read-only.

Added in v0.6.0: read-only heating-curve sensors for DG1/SG2
(registers 34–37) and the DG1/SG2 curve offset selector (5140/5141, raw
0–4 = −4/−2/0/+2/+4 K, plus a derived offset in K). These registers are **not**
in Ecoforest's official Modbus guide; they come from `Registers.csv` and
community lists, so check them against the heat pump panel before relying on
them. `t_dg1_h` (register 3) is the heat pump flow temperature and `t_heating`
(register 200) the heating buffer tank temperature; only their display names
changed, keys and entity IDs are unchanged.

## Expanding to more registers

`Registers.csv` from the bytestorm repo documents roughly 300 BMS
registers/coils in total; this integration only wires up the ~30 that the
HTTP integration exposes, to guarantee entity parity. The `MAPPING` dict in
`api.py` and the `REQUESTS` batches are the only places that need to grow if
you want more — the platform files (`sensor.py`, `switch.py`, `number.py`,
`button.py`) will pick up new entries automatically.
