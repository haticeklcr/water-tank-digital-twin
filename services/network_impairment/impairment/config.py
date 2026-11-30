"""Runtime settings of the relay, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class RuntimeSettings:
    mqtt_host: str
    mqtt_port: int
    client_id: str
    log_level: str
    stats_interval_s: float
    duration_s: float

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "RuntimeSettings":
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
        return cls(
            mqtt_host=source.get("MQTT_HOST", "localhost"),
            mqtt_port=int(port_text),
            client_id=source.get("MQTT_CLIENT_ID", "network_impairment"),
            log_level=source.get("LOG_LEVEL", "INFO").upper(),
            stats_interval_s=interval,
            duration_s=duration_s,
        )
