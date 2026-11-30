"""Runtime settings of the InfluxDB writer, read from environment variables."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


def _number(source: Mapping[str, str], name: str, default: str, minimum: float, allow_equal: bool) -> float:
    text = source.get(name, default)
    try:
        value = float(text)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number, got '{text}'") from exc
    if value < minimum or (value == minimum and not allow_equal):
        relation = ">=" if allow_equal else ">"
        raise ValueError(f"{name} must be {relation} {minimum:g}")
    return value


def _required(source: Mapping[str, str], name: str) -> str:
    value = source.get(name, "").strip()
    if not value:
        raise ValueError(f"{name} must be set")
    return value


@dataclass(frozen=True)
class RuntimeSettings:
    mqtt_host: str
    mqtt_port: int
    client_id: str
    log_level: str
    stats_interval_s: float
    duration_s: float
    influx_url: str
    influx_token: str
    influx_org: str
    influx_bucket: str
    flush_interval_ms: int

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> RuntimeSettings:
        source = os.environ if env is None else env
        port_text = source.get("MQTT_PORT", "1883")
        if not port_text.isdigit():
            raise ValueError(f"MQTT_PORT must be an integer, got '{port_text}'")
        return cls(
            mqtt_host=source.get("MQTT_HOST", "localhost"),
            mqtt_port=int(port_text),
            client_id=source.get("MQTT_CLIENT_ID", "influx_writer"),
            log_level=source.get("LOG_LEVEL", "INFO").upper(),
            stats_interval_s=_number(source, "STATS_INTERVAL_S", "30", 0, allow_equal=False),
            duration_s=_number(source, "RUN_DURATION_S", "0", 0, allow_equal=True),
            influx_url=source.get("INFLUX_URL", "http://localhost:8086"),
            influx_token=_required(source, "INFLUX_TOKEN"),
            influx_org=_required(source, "INFLUX_ORG"),
            influx_bucket=_required(source, "INFLUX_BUCKET"),
            flush_interval_ms=int(_number(source, "INFLUX_FLUSH_INTERVAL_MS", "1000", 0, allow_equal=False)),
        )
