"""Builders and parsers for the MQTT payloads defined in CONTRACT.md."""

from __future__ import annotations

import json
from typing import Any

from simulator.model import TankState
from simulator.sensor import SensorReading

SCHEMA_VERSION = "0.1"
SOURCE = "simulator"

TOPIC_TELEMETRY_RAW = "tank/telemetry/raw"
TOPIC_GROUNDTRUTH = "tank/groundtruth"
TOPIC_PUMP_COMMAND = "pump/command"

QOS_TELEMETRY = 0
QOS_GROUNDTRUTH = 1
QOS_PUMP_COMMAND = 1

LEVEL_DECIMALS = 4
FLOW_DECIMALS = 6


def _envelope(ts_ms: int, seq: int) -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "ts": ts_ms, "source": SOURCE, "seq": seq}


def build_telemetry(tank_id: str, reading: SensorReading, ts_ms: int, seq: int) -> dict[str, Any]:
    payload = _envelope(ts_ms, seq)
    payload.update(
        tank_id=tank_id,
        level_m=round(reading.level_m, LEVEL_DECIMALS),
        outflow_m3s=round(reading.outflow_m3s, FLOW_DECIMALS),
        pump_state=reading.pump_state,
    )
    return payload


def build_groundtruth(
    tank_id: str,
    state: TankState,
    active_faults: list[str],
    ts_ms: int,
    seq: int,
    telemetry_seq: int,
) -> dict[str, Any]:
    payload = _envelope(ts_ms, seq)
    payload.update(
        tank_id=tank_id,
        telemetry_seq=telemetry_seq,
        level_m=round(state.level_m, LEVEL_DECIMALS),
        inflow_m3s=round(state.inflow_m3s, FLOW_DECIMALS),
        pump_flow_m3s=round(state.pump_flow_m3s, FLOW_DECIMALS),
        outflow_m3s=round(state.outflow_m3s, FLOW_DECIMALS),
        leak_flow_m3s=round(state.leak_flow_m3s, FLOW_DECIMALS),
        pump_state=state.pump_state,
        active_faults=list(active_faults),
        overflow=state.overflow,
        dry_run=state.dry_run,
    )
    return payload


def encode(payload: dict[str, Any]) -> str:
    return json.dumps(payload, separators=(",", ":"), allow_nan=False)


def parse_pump_command(raw: bytes | str) -> str:
    """Return 'ON' or 'OFF' from a pump/command payload, or raise ValueError."""
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"pump/command payload is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("pump/command payload is not a JSON object")
    command = data.get("command")
    if command not in ("ON", "OFF"):
        raise ValueError(f"pump/command field 'command' must be 'ON' or 'OFF', got {command!r}")
    return command
