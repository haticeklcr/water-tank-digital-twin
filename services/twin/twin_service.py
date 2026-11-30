"""Digital twin service of the water tank.

Subscribes to ``tank/telemetry`` and ``pump/command``, predicts the water level
with the tank mass balance and publishes ``twin/state`` (CONTRACT.md v0.1).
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

import paho.mqtt.client as mqtt
import yaml

SERVICE_NAME = "twin"
SCHEMA_VERSION = "0.1"
TELEMETRY_TOPIC = "tank/telemetry"
PUMP_COMMAND_TOPIC = "pump/command"
TWIN_STATE_TOPIC = "twin/state"
TELEMETRY_QOS = 0
PUMP_COMMAND_QOS = 1
TWIN_STATE_QOS = 0
PUMP_STATES = ("ON", "OFF")
LEVEL_DECIMALS = 4

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "tank_params.yaml"
ENV_FILE = REPO_ROOT / ".env"

log = logging.getLogger(SERVICE_NAME)


@dataclass(frozen=True)
class TankParams:
    """Nominal tank parameters known to the twin."""

    tank_id: str
    area_m2: float
    height_m: float
    inflow_nominal_m3s: float
    pump_flow_m3s: float


@dataclass(frozen=True)
class Telemetry:
    """Fields of a telemetry message used by the twin."""

    seq: int
    ts: int
    tank_id: str | None
    level_m: float
    outflow_m3s: float
    pump_state: str


@dataclass(frozen=True)
class RuntimeSettings:
    """Runtime settings defined by the D-014 convention."""

    mqtt_host: str
    mqtt_port: int
    client_id: str
    run_duration_s: float


def load_tank_params(path: Path) -> TankParams:
    """Read the nominal tank parameters from the shared parameter file."""
    with path.open(encoding="utf-8") as handle:
        config = yaml.safe_load(handle)
    tank = config["tank"]
    flows = config["flows"]
    params = TankParams(
        tank_id=str(tank["tank_id"]),
        area_m2=float(tank["area_m2"]),
        height_m=float(tank["height_m"]),
        inflow_nominal_m3s=float(flows["inflow_nominal_m3s"]),
        pump_flow_m3s=float(flows["pump_flow_m3s"]),
    )
    if params.area_m2 <= 0 or params.height_m <= 0:
        raise ValueError("area_m2 and height_m must be positive")
    return params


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


def _is_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse_telemetry(payload: bytes) -> Telemetry | None:
    """Return the telemetry fields used by the twin, or None if invalid."""
    try:
        message = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(message, dict):
        return None
    seq = message.get("seq")
    ts = message.get("ts")
    level = message.get("level_m")
    outflow = message.get("outflow_m3s")
    state = message.get("pump_state")
    tank_id = message.get("tank_id")
    if not (_is_integer(seq) and _is_integer(ts)):
        return None
    if not (_is_number(level) and _is_number(outflow)) or state not in PUMP_STATES:
        return None
    return Telemetry(
        seq=seq,
        ts=ts,
        tank_id=tank_id if isinstance(tank_id, str) else None,
        level_m=float(level),
        outflow_m3s=float(outflow),
        pump_state=state,
    )


def parse_pump_command(payload: bytes) -> str | None:
    """Return 'ON' or 'OFF' from a pump/command payload, or None if invalid."""
    try:
        message = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(message, dict):
        return None
    command = message.get("command")
    return command if command in PUMP_STATES else None


def predict_level(
    level_m: float,
    dt_s: float,
    pump_on: bool,
    outflow_m3s: float,
    params: TankParams,
) -> float:
    """Advance the level by one explicit Euler step of the mass balance."""
    pump_flow = params.pump_flow_m3s if pump_on else 0.0
    net_flow = params.inflow_nominal_m3s + pump_flow - outflow_m3s
    predicted = level_m + dt_s * net_flow / params.area_m2
    return min(max(predicted, 0.0), params.height_m)


class TwinService:
    """Keeps the twin state and turns telemetry into twin/state messages."""

    def __init__(self, params: TankParams) -> None:
        self.params = params
        self.seq = 0
        self.commanded_pump: str | None = None
        self.last_seq: int | None = None
        self.last_ts: int | None = None
        self.level_est: float | None = None
        self.missed_since_publish = 0

    def handle_pump_command(self, command: str) -> None:
        """Record the latest commanded pump state."""
        self.commanded_pump = command

    def handle_telemetry(self, telemetry: Telemetry, now_ms: int) -> dict | None:
        """Update the twin with one telemetry message and return twin/state."""
        if self.last_seq is not None and self.last_ts is not None:
            if telemetry.seq <= self.last_seq:
                if telemetry.ts <= self.last_ts:
                    log.debug("Ignored stale telemetry seq=%d", telemetry.seq)
                    return None
                log.info(
                    "Telemetry publisher restarted (seq %d -> %d)",
                    self.last_seq,
                    telemetry.seq,
                )
                self.level_est = None
            else:
                self.missed_since_publish += telemetry.seq - self.last_seq - 1

        if self.level_est is None or self.last_ts is None:
            level_pred = telemetry.level_m
        else:
            dt_s = (telemetry.ts - self.last_ts) / 1000.0
            pump_state = self.commanded_pump or telemetry.pump_state
            level_pred = predict_level(
                self.level_est,
                dt_s,
                pump_state == "ON",
                telemetry.outflow_m3s,
                self.params,
            )

        residual = telemetry.level_m - level_pred
        self.level_est = telemetry.level_m
        self.last_seq = telemetry.seq
        self.last_ts = telemetry.ts

        payload = {
            "schema_version": SCHEMA_VERSION,
            "ts": now_ms,
            "source": SERVICE_NAME,
            "seq": self.seq,
            "tank_id": telemetry.tank_id or self.params.tank_id,
            "telemetry_seq": telemetry.seq,
            "telemetry_ts": telemetry.ts,
            "level_pred_m": round(level_pred, LEVEL_DECIMALS),
            "level_est_m": round(self.level_est, LEVEL_DECIMALS),
            "residual_m": round(residual, LEVEL_DECIMALS),
            "sync_lag_ms": now_ms - telemetry.ts,
            "missed_messages": self.missed_since_publish,
            "health": "OK",
        }
        self.seq += 1
        self.missed_since_publish = 0
        return payload


def run(service: TwinService, settings: RuntimeSettings) -> None:
    """Connect to the broker and process messages until stopped."""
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
        client.subscribe(
            [(TELEMETRY_TOPIC, TELEMETRY_QOS), (PUMP_COMMAND_TOPIC, PUMP_COMMAND_QOS)]
        )
        log.info("Subscribed to %s and %s", TELEMETRY_TOPIC, PUMP_COMMAND_TOPIC)

    def on_disconnect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.warning("Disconnected (%s), reconnecting", reason_code)
        else:
            log.info("Disconnected")

    def on_message(client, userdata, message):
        if message.topic == PUMP_COMMAND_TOPIC:
            command = parse_pump_command(message.payload)
            if command is None:
                log.warning("Ignored invalid message on %s", message.topic)
                return
            service.handle_pump_command(command)
            log.info("Pump command received: %s", command)
            return
        telemetry = parse_telemetry(message.payload)
        if telemetry is None:
            log.warning("Ignored invalid message on %s", message.topic)
            return
        state = service.handle_telemetry(telemetry, int(time.time() * 1000))
        if state is None:
            return
        payload = json.dumps(state, separators=(",", ":"), allow_nan=False)
        client.publish(TWIN_STATE_TOPIC, payload, qos=TWIN_STATE_QOS)
        if state["missed_messages"]:
            log.warning(
                "Telemetry gap: %d message(s) missed before seq=%d",
                state["missed_messages"],
                state["telemetry_seq"],
            )
        if state["seq"] % 10 == 0:
            log.info(
                "seq=%d telemetry_seq=%d level_est=%.4f m residual=%+.4f m "
                "sync_lag=%d ms",
                state["seq"],
                state["telemetry_seq"],
                state["level_est_m"],
                state["residual_m"],
                state["sync_lag_ms"],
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
    """Entry point of the twin service."""
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config_path = Path(os.environ.get("CONFIG_PATH", DEFAULT_CONFIG_PATH))
    try:
        params = load_tank_params(config_path)
        settings = load_runtime_settings()
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        log.error("Startup failed: %s", exc)
        return 1
    log.info(
        "Tank %s: area=%.3f m2 inflow=%.4f m3/s pump=%.4f m3/s from %s",
        params.tank_id,
        params.area_m2,
        params.inflow_nominal_m3s,
        params.pump_flow_m3s,
        config_path,
    )
    run(TwinService(params), settings)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
