"""Runtime settings of the relay and initial values from the shared tank parameters."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from impairment.health import DEFAULT_HEALTH_FILE
from impairment.network import NetworkSettings


@dataclass(frozen=True)
class RuntimeSettings:
    mqtt_host: str
    mqtt_port: int
    client_id: str
    config_path: Path
    log_level: str
    stats_interval_s: float
    duration_s: float
    health_file: Path = Path(DEFAULT_HEALTH_FILE)
    heartbeat_interval_s: float = 5.0
    random_seed: int | None = None

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> RuntimeSettings:
        source = os.environ if env is None else env
        port_text = source.get("MQTT_PORT", "1883")
        if not port_text.isdigit():
            raise ValueError(f"MQTT_PORT must be an integer, got '{port_text}'")
        interval_text = source.get("STATS_INTERVAL_S", "30")
        try:
            interval = float(interval_text)
        except ValueError as exc:
            raise ValueError(f"STATS_INTERVAL_S must be a number, got '{interval_text}'") from exc
        if interval <= 0:
            raise ValueError("STATS_INTERVAL_S must be > 0")
        duration_text = source.get("RUN_DURATION_S", "0")
        try:
            duration_s = float(duration_text)
        except ValueError as exc:
            raise ValueError(f"RUN_DURATION_S must be a number, got '{duration_text}'") from exc
        if duration_s < 0:
            raise ValueError("RUN_DURATION_S must be >= 0 (0 means run until stopped)")
        heartbeat_text = source.get("HEARTBEAT_INTERVAL_S", "5")
        try:
            heartbeat_interval_s = float(heartbeat_text)
        except ValueError as exc:
            raise ValueError(f"HEARTBEAT_INTERVAL_S must be a number, got '{heartbeat_text}'") from exc
        if heartbeat_interval_s <= 0:
            raise ValueError("HEARTBEAT_INTERVAL_S must be > 0")
        seed_text = source.get("RANDOM_SEED", "").strip()
        if seed_text and not seed_text.lstrip("-").isdigit():
            raise ValueError(f"RANDOM_SEED must be an integer, got '{seed_text}'")
        return cls(
            mqtt_host=source.get("MQTT_HOST", "localhost"),
            mqtt_port=int(port_text),
            client_id=source.get("MQTT_CLIENT_ID", "network_impairment"),
            config_path=Path(source.get("CONFIG_PATH", "/app/config/tank_params.yaml")),
            log_level=source.get("LOG_LEVEL", "INFO").upper(),
            stats_interval_s=interval,
            duration_s=duration_s,
            health_file=Path(source.get("HEALTH_FILE", DEFAULT_HEALTH_FILE)),
            heartbeat_interval_s=heartbeat_interval_s,
            random_seed=int(seed_text) if seed_text else None,
        )


@dataclass(frozen=True)
class InitialConfig:
    network: NetworkSettings
    random_seed: int


def parse_initial_config(data: Any) -> InitialConfig:
    if not isinstance(data, dict):
        raise ValueError("tank parameters must be a mapping")
    network = data.get("network")
    if not isinstance(network, dict):
        raise ValueError("missing section 'network'")
    simulation = data.get("simulation")
    if not isinstance(simulation, dict):
        raise ValueError("missing section 'simulation'")
    seed = simulation.get("random_seed")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError("simulation.random_seed must be an integer")
    return InitialConfig(network=NetworkSettings.from_mapping(network), random_seed=seed)


def load_initial_config(path: Path | str) -> InitialConfig:
    with Path(path).open(encoding="utf-8") as handle:
        return parse_initial_config(yaml.safe_load(handle))
