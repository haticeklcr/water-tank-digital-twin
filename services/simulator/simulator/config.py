"""Loading and validation of the shared tank parameters and runtime settings."""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import yaml

SUPPORTED_SCHEMA_VERSIONS = {"0.1"}


@dataclass(frozen=True)
class TankConfig:
    tank_id: str
    area_m2: float
    height_m: float
    initial_level_m: float


@dataclass(frozen=True)
class FlowConfig:
    inflow_nominal_m3s: float
    pump_flow_m3s: float
    outflow_nominal_m3s: float
    outflow_variation_std_m3s: float


@dataclass(frozen=True)
class SafetyLimits:
    dry_run_level_m: float
    overflow_level_m: float


@dataclass(frozen=True)
class SimulationConfig:
    step_s: float
    publish_period_s: float
    random_seed: int
    initial_pump_state: str


@dataclass(frozen=True)
class SensorConfig:
    level_noise_std_m: float
    outflow_noise_std_m3s: float


@dataclass(frozen=True)
class LeakConfig:
    max_rate_m3s: float
    ramp_s: float


@dataclass(frozen=True)
class FaultDefaults:
    leak: LeakConfig
    stuck_sensor_mode: str
    pump_failure_delivered_flow_ratio: float


@dataclass(frozen=True)
class SimulatorConfig:
    schema_version: str
    tank: TankConfig
    flows: FlowConfig
    safety: SafetyLimits
    simulation: SimulationConfig
    sensor: SensorConfig
    faults: FaultDefaults


@dataclass(frozen=True)
class RuntimeSettings:
    mqtt_host: str
    mqtt_port: int
    client_id: str
    config_path: Path
    log_level: str
    duration_s: float
    random_seed: int | None = None

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "RuntimeSettings":
        source = os.environ if env is None else env
        port_text = source.get("MQTT_PORT", "1883")
        if not port_text.isdigit():
            raise ValueError(f"MQTT_PORT must be an integer, got '{port_text}'")
        duration_text = source.get("RUN_DURATION_S", "0")
        try:
            duration_s = float(duration_text)
        except ValueError as exc:
            raise ValueError(f"RUN_DURATION_S must be a number, got '{duration_text}'") from exc
        if duration_s < 0:
            raise ValueError("RUN_DURATION_S must be >= 0 (0 means run until stopped)")
        seed_text = source.get("RANDOM_SEED", "").strip()
        if seed_text and not seed_text.lstrip("-").isdigit():
            raise ValueError(f"RANDOM_SEED must be an integer, got '{seed_text}'")
        random_seed = int(seed_text) if seed_text else None
        return cls(
            mqtt_host=source.get("MQTT_HOST", "localhost"),
            mqtt_port=int(port_text),
            client_id=source.get("MQTT_CLIENT_ID", "simulator"),
            config_path=Path(source.get("CONFIG_PATH", "/app/config/tank_params.yaml")),
            log_level=source.get("LOG_LEVEL", "INFO").upper(),
            duration_s=duration_s,
            random_seed=random_seed,
        )


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name)
    if not isinstance(value, dict):
        raise ValueError(f"Missing or invalid section '{name}' in tank parameters")
    return value


def _number(section: dict[str, Any], key: str, section_name: str) -> float:
    if key not in section:
        raise ValueError(f"Missing key '{section_name}.{key}'")
    value = section[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"'{section_name}.{key}' must be a number, got {value!r}")
    return float(value)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def parse_config(data: dict[str, Any]) -> SimulatorConfig:
    schema_version = str(data.get("schema_version", ""))
    _require(
        schema_version in SUPPORTED_SCHEMA_VERSIONS,
        f"Unsupported schema_version '{schema_version}', expected one of {sorted(SUPPORTED_SCHEMA_VERSIONS)}",
    )

    tank_s = _section(data, "tank")
    flows_s = _section(data, "flows")
    safety_s = _section(data, "safety_limits")
    control_s = _section(data, "control")
    sim_s = _section(data, "simulation")
    sensor_s = _section(data, "sensor")
    faults_s = _section(data, "faults")
    leak_s = _section(faults_s, "leak")
    stuck_s = _section(faults_s, "stuck_sensor")
    pump_s = _section(faults_s, "pump_failure")

    tank = TankConfig(
        tank_id=str(tank_s.get("tank_id", "")),
        area_m2=_number(tank_s, "area_m2", "tank"),
        height_m=_number(tank_s, "height_m", "tank"),
        initial_level_m=_number(tank_s, "initial_level_m", "tank"),
    )
    flows = FlowConfig(
        inflow_nominal_m3s=_number(flows_s, "inflow_nominal_m3s", "flows"),
        pump_flow_m3s=_number(flows_s, "pump_flow_m3s", "flows"),
        outflow_nominal_m3s=_number(flows_s, "outflow_nominal_m3s", "flows"),
        outflow_variation_std_m3s=_number(flows_s, "outflow_variation_std_m3s", "flows"),
    )
    safety = SafetyLimits(
        dry_run_level_m=_number(safety_s, "dry_run_level_m", "safety_limits"),
        overflow_level_m=_number(safety_s, "overflow_level_m", "safety_limits"),
    )
    simulation = SimulationConfig(
        step_s=_number(sim_s, "step_s", "simulation"),
        publish_period_s=_number(sim_s, "publish_period_s", "simulation"),
        random_seed=int(_number(sim_s, "random_seed", "simulation")),
        initial_pump_state=str(control_s.get("initial_pump_state", "OFF")).upper(),
    )
    sensor = SensorConfig(
        level_noise_std_m=_number(sensor_s, "level_noise_std_m", "sensor"),
        outflow_noise_std_m3s=_number(sensor_s, "outflow_noise_std_m3s", "sensor"),
    )
    faults = FaultDefaults(
        leak=LeakConfig(
            max_rate_m3s=_number(leak_s, "max_rate_m3s", "faults.leak"),
            ramp_s=_number(leak_s, "ramp_s", "faults.leak"),
        ),
        stuck_sensor_mode=str(stuck_s.get("mode", "")),
        pump_failure_delivered_flow_ratio=_number(pump_s, "delivered_flow_ratio", "faults.pump_failure"),
    )

    _require(bool(tank.tank_id), "tank.tank_id must not be empty")
    _require(tank.area_m2 > 0, "tank.area_m2 must be > 0")
    _require(tank.height_m > 0, "tank.height_m must be > 0")
    _require(0 <= tank.initial_level_m <= tank.height_m, "tank.initial_level_m must be within [0, height_m]")
    _require(flows.inflow_nominal_m3s >= 0, "flows.inflow_nominal_m3s must be >= 0")
    _require(flows.pump_flow_m3s > 0, "flows.pump_flow_m3s must be > 0")
    _require(flows.outflow_nominal_m3s >= 0, "flows.outflow_nominal_m3s must be >= 0")
    _require(flows.outflow_variation_std_m3s >= 0, "flows.outflow_variation_std_m3s must be >= 0")
    _require(
        0 <= safety.dry_run_level_m < safety.overflow_level_m <= tank.height_m,
        "safety_limits must satisfy 0 <= dry_run_level_m < overflow_level_m <= tank.height_m",
    )
    _require(simulation.step_s > 0, "simulation.step_s must be > 0")
    _require(simulation.publish_period_s > 0, "simulation.publish_period_s must be > 0")
    _require(
        simulation.initial_pump_state in {"ON", "OFF"},
        "control.initial_pump_state must be 'ON' or 'OFF'",
    )
    _require(sensor.level_noise_std_m >= 0, "sensor.level_noise_std_m must be >= 0")
    _require(sensor.outflow_noise_std_m3s >= 0, "sensor.outflow_noise_std_m3s must be >= 0")
    _require(faults.leak.max_rate_m3s >= 0, "faults.leak.max_rate_m3s must be >= 0")
    _require(faults.leak.ramp_s >= 0, "faults.leak.ramp_s must be >= 0")
    _require(faults.stuck_sensor_mode == "freeze_last_value", "faults.stuck_sensor.mode must be 'freeze_last_value'")
    _require(
        0 <= faults.pump_failure_delivered_flow_ratio <= 1,
        "faults.pump_failure.delivered_flow_ratio must be within [0, 1]",
    )

    return SimulatorConfig(
        schema_version=schema_version,
        tank=tank,
        flows=flows,
        safety=safety,
        simulation=simulation,
        sensor=sensor,
        faults=faults,
    )


def with_seed(config: SimulatorConfig, seed: int | None) -> SimulatorConfig:
    if seed is None:
        return config
    return replace(config, simulation=replace(config.simulation, random_seed=seed))


def load_config(path: Path | str) -> SimulatorConfig:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Tank parameter file not found: {path}")
    with path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"Tank parameter file is not a mapping: {path}")
    return parse_config(data)
