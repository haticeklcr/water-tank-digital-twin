"""Hysteresis-based pump control service.

Subscribes to ``tank/telemetry`` and publishes ``pump/command`` whenever the
measured level crosses a hysteresis threshold (CONTRACT.md v0.1).
"""

from __future__ import annotations

import json
import logging
import math
import os
import signal
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt
import yaml

SERVICE_NAME = "control"
SCHEMA_VERSION = "0.1"
TELEMETRY_TOPIC = "tank/telemetry"
PUMP_COMMAND_TOPIC = "pump/command"
TELEMETRY_QOS = 0
PUMP_COMMAND_QOS = 1
PUMP_STATES = ("ON", "OFF")
COMMAND_RETRY_S = 5.0

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "tank_params.yaml"
ENV_FILE = REPO_ROOT / ".env"

log = logging.getLogger(SERVICE_NAME)


@dataclass(frozen=True)
class Thresholds:
    """Hysteresis switching levels in metres."""

    low_m: float
    high_m: float


@dataclass(frozen=True)
class Telemetry:
    """Fields of a telemetry message used by the control service."""

    seq: Any
    level_m: float
    pump_state: str


def load_thresholds(path: Path) -> Thresholds:
    """Read the hysteresis thresholds from the shared parameter file."""
    with path.open(encoding="utf-8") as handle:
        config = yaml.safe_load(handle)
    control = config["control"]
    thresholds = Thresholds(
        low_m=float(control["low_threshold_m"]),
        high_m=float(control["high_threshold_m"]),
    )
    if not thresholds.low_m < thresholds.high_m:
        raise ValueError("low_threshold_m must be lower than high_threshold_m")
    return thresholds


def read_env_file(path: Path) -> dict[str, str]:
    """Parse simple KEY=VALUE lines from a local .env file."""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


@dataclass(frozen=True)
class RuntimeSettings:
    """Runtime settings defined by the D-014 convention."""

    mqtt_host: str
    mqtt_port: int
    client_id: str
    run_duration_s: float


def load_runtime_settings() -> RuntimeSettings:
    """Read runtime settings from the environment or the local .env file."""
    file_values = read_env_file(ENV_FILE)

    def setting(name: str, default: str) -> str:
        return os.environ.get(name) or file_values.get(name) or default

    port_text = setting("MQTT_PORT", "1883")
    if not port_text.isdigit():
        raise ValueError(f"invalid MQTT_PORT: {port_text!r}")
    duration = float(setting("RUN_DURATION_S", "0"))
    if not math.isfinite(duration) or duration < 0:
        raise ValueError("RUN_DURATION_S must be >= 0 (0 means run until stopped)")
    return RuntimeSettings(
        mqtt_host=setting("MQTT_HOST", "localhost"),
        mqtt_port=int(port_text),
        client_id=setting("MQTT_CLIENT_ID", SERVICE_NAME),
        run_duration_s=duration,
    )


def parse_telemetry(payload: bytes) -> Telemetry | None:
    """Extract the level and reported pump state, or None if invalid."""
    try:
        message = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(message, dict):
        return None
    level = message.get("level_m")
    state = message.get("pump_state")
    if isinstance(level, bool) or not isinstance(level, (int, float)):
        return None
    if not math.isfinite(level) or state not in PUMP_STATES:
        return None
    return Telemetry(seq=message.get("seq"), level_m=float(level), pump_state=state)


def decide(
    level_m: float, pump_state: str, thresholds: Thresholds
) -> tuple[str, str] | None:
    """Return (command, reason) when the pump must switch, otherwise None."""
    if pump_state == "OFF" and level_m <= thresholds.low_m:
        return "ON", "LOW_THRESHOLD"
    if pump_state == "ON" and level_m >= thresholds.high_m:
        return "OFF", "HIGH_THRESHOLD"
    return None


class ControlService:
    """Turns telemetry into pump commands using hysteresis."""

    def __init__(self, thresholds: Thresholds) -> None:
        self.thresholds = thresholds
        self.seq = 0
        self.pending_command: str | None = None
        self.pending_since = 0.0

    def handle_telemetry(self, telemetry: Telemetry, now: float) -> dict | None:
        """Return the pump command payload to publish, or None."""
        if self.pending_command == telemetry.pump_state:
            self.pending_command = None
        decision = decide(telemetry.level_m, telemetry.pump_state, self.thresholds)
        if decision is None:
            return None
        command, reason = decision
        if (
            command == self.pending_command
            and now - self.pending_since < COMMAND_RETRY_S
        ):
            return None
        self.pending_command = command
        self.pending_since = now
        payload = {
            "schema_version": SCHEMA_VERSION,
            "ts": int(now * 1000),
            "source": SERVICE_NAME,
            "seq": self.seq,
            "command": command,
            "reason": reason,
            "level_m": telemetry.level_m,
        }
        self.seq += 1
        return payload


def run(service: ControlService, settings: RuntimeSettings) -> None:
    """Connect to the broker and process telemetry until stopped."""
    host, port = settings.mqtt_host, settings.mqtt_port
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, client_id=settings.client_id
    )
    client.reconnect_delay_set(min_delay=1, max_delay=10)

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("Connection refused: %s", reason_code)
            return
        log.info("Connected to %s:%d as '%s'", host, port, settings.client_id)
        client.subscribe(TELEMETRY_TOPIC, qos=TELEMETRY_QOS)
        log.info("Subscribed to %s", TELEMETRY_TOPIC)

    def on_disconnect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.warning("Disconnected (%s), reconnecting", reason_code)
        else:
            log.info("Disconnected")

    def on_message(client, userdata, message):
        telemetry = parse_telemetry(message.payload)
        if telemetry is None:
            log.warning("Ignored invalid message on %s", message.topic)
            return
        command = service.handle_telemetry(telemetry, time.time())
        if command is None:
            return
        payload = json.dumps(command, separators=(",", ":"), allow_nan=False)
        client.publish(PUMP_COMMAND_TOPIC, payload, qos=PUMP_COMMAND_QOS)
        log.info(
            "Published %s seq=%d command=%s reason=%s level_m=%.4f "
            "(telemetry seq=%s)",
            PUMP_COMMAND_TOPIC,
            command["seq"],
            command["command"],
            command["reason"],
            command["level_m"],
            telemetry.seq,
        )

    def stop(signum, frame):
        log.info("Stopping")
        client.disconnect()

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    if settings.run_duration_s > 0:
        timer = threading.Timer(settings.run_duration_s, stop, args=(None, None))
        timer.daemon = True
        timer.start()

    client.connect_async(host, port, keepalive=30)
    client.loop_forever(retry_first_connection=True)


def main() -> int:
    """Entry point of the control service."""
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config_path = Path(os.environ.get("CONFIG_PATH", DEFAULT_CONFIG_PATH))
    try:
        thresholds = load_thresholds(config_path)
        settings = load_runtime_settings()
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        log.error("Startup failed: %s", exc)
        return 1
    log.info(
        "Thresholds low=%.3f m high=%.3f m from %s",
        thresholds.low_m,
        thresholds.high_m,
        config_path,
    )
    run(ControlService(thresholds), settings)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
