"""Builders and parsers for the MQTT payloads defined in CONTRACT.md."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from simulator.model import TankState
from simulator.sensor import SensorReading

SCHEMA_VERSION = "0.1"
SOURCE = "simulator"

TOPIC_TELEMETRY_RAW = "tank/telemetry/raw"
TOPIC_GROUNDTRUTH = "tank/groundtruth"
TOPIC_PUMP_COMMAND = "pump/command"
TOPIC_FAULTS_CONTROL = "faults/control"
TOPIC_FAULTS_EVENTS = "faults/events"

QOS_TELEMETRY = 0
QOS_GROUNDTRUTH = 1
QOS_PUMP_COMMAND = 1
QOS_FAULTS = 1

FAULT_TYPES = ("LEAK", "STUCK_SENSOR", "PUMP_FAILURE")
FAULT_ACTIONS = ("START", "STOP")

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


@dataclass(frozen=True)
class FaultCommand:
    fault_id: str
    type: str
    action: str
    params: dict[str, float] = field(default_factory=dict)


def parse_fault_command(raw: bytes | str) -> FaultCommand:
    """Return a validated FaultCommand from a faults/control payload, or raise ValueError."""
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"faults/control payload is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("faults/control payload is not a JSON object")
    fault_id = data.get("fault_id")
    if not isinstance(fault_id, str) or not fault_id:
        raise ValueError("faults/control field 'fault_id' must be a non-empty string")
    fault_type = data.get("type")
    if fault_type not in FAULT_TYPES:
        raise ValueError(f"faults/control field 'type' must be one of {FAULT_TYPES}, got {fault_type!r}")
    action = data.get("action")
    if action not in FAULT_ACTIONS:
        raise ValueError(f"faults/control field 'action' must be one of {FAULT_ACTIONS}, got {action!r}")
    params = data.get("params", {})
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise ValueError("faults/control field 'params' must be an object")
    for key, value in params.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"faults/control param '{key}' must be a number, got {value!r}")
    return FaultCommand(fault_id=fault_id, type=fault_type, action=action,
                        params={k: float(v) for k, v in params.items()})


def build_fault_event(
    fault_id: str, fault_type: str, event: str, telemetry_seq: int, ts_ms: int, seq: int
) -> dict[str, Any]:
    payload = _envelope(ts_ms, seq)
    payload.update(fault_id=fault_id, type=fault_type, event=event, telemetry_seq=telemetry_seq)
    return payload
