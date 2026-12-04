"""Digital twin service of the water tank.

Subscribes to ``tank/telemetry`` and ``pump/command``, predicts the water level
with the tank mass balance and publishes ``twin/state`` and ``alerts``
(CONTRACT.md v0.1). Fault detection is in ``detection.py`` (D-027).
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import detection as dt
import paho.mqtt.client as mqtt
import yaml
from wt_common import runtime
from wt_common.runtime import RuntimeSettings

SERVICE_NAME = "twin"
SCHEMA_VERSION = "0.1"
TELEMETRY_TOPIC = "tank/telemetry"
PUMP_COMMAND_TOPIC = "pump/command"
TWIN_STATE_TOPIC = "twin/state"
ALERTS_TOPIC = "alerts"
TELEMETRY_QOS = 0
PUMP_COMMAND_QOS = 1
TWIN_STATE_QOS = 0
ALERTS_QOS = 1
TIMEOUT_CHECK_INTERVAL_S = 1.0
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
    level_noise_std_m: float
    outflow_noise_std_m3s: float
    step_s: float = 1.0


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
class PumpCommand:
    """A pump command with its publish time (epoch ms)."""

    ts: int
    command: str




def load_tank_params(path: Path) -> TankParams:
    """Read the nominal tank parameters from the shared parameter file."""
    with path.open(encoding="utf-8") as handle:
        config = yaml.safe_load(handle)
    tank = config["tank"]
    flows = config["flows"]
    sensor = config["sensor"]
    simulation = config.get("simulation", {})
    params = TankParams(
        tank_id=str(tank["tank_id"]),
        area_m2=float(tank["area_m2"]),
        height_m=float(tank["height_m"]),
        inflow_nominal_m3s=float(flows["inflow_nominal_m3s"]),
        pump_flow_m3s=float(flows["pump_flow_m3s"]),
        level_noise_std_m=float(sensor["level_noise_std_m"]),
        outflow_noise_std_m3s=float(sensor["outflow_noise_std_m3s"]),
        step_s=float(simulation.get("step_s", 1.0)),
    )
    if params.area_m2 <= 0 or params.height_m <= 0 or params.step_s <= 0:
        raise ValueError("area_m2, height_m and step_s must be positive")
    if params.level_noise_std_m < 0 or params.outflow_noise_std_m3s < 0:
        raise ValueError("sensor noise standard deviations must be >= 0")
    return params


def load_runtime_settings() -> RuntimeSettings:
    """Read the D-014 runtime settings of this service."""
    return runtime.load_runtime_settings(SERVICE_NAME, ENV_FILE)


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


def parse_pump_command(payload: bytes) -> PumpCommand | None:
    """Return the command and its ts from a pump/command payload, or None."""
    try:
        message = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(message, dict):
        return None
    command = message.get("command")
    ts = message.get("ts")
    if command not in PUMP_STATES or not _is_integer(ts):
        return None
    return PumpCommand(ts=ts, command=command)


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
    """Keeps the twin state and turns telemetry into twin/state messages.

    The level estimate is corrected with a scalar Kalman filter (D-025): the
    prediction variance grows with the elapsed time, the measurement variance
    is the sensor noise, and the gain follows from both.
    """

    def __init__(self, params: TankParams, detector: dt.FaultDetector | None = None) -> None:
        self.params = params
        self.detector = detector
        self.alert_seq = 0
        self.outbox: list[dict] = []
        self.seq = 0
        self.last_seq: int | None = None
        self.last_ts: int | None = None
        self.level_est: float | None = None
        self.level_var = 0.0
        self.last_gain = 1.0
        self.missed_since_publish = 0
        self.pump_state: str | None = None
        self.pump_events: list[PumpCommand] = []
        self.measurement_var = params.level_noise_std_m**2
        self.process_var_per_s2 = (params.outflow_noise_std_m3s / params.area_m2) ** 2

    def switch_time_ms(self, command_ts: int) -> int:
        """Time from which the simulator applies a pump command (D-025).

        The tank applies a command at its next step, for the whole step, so the
        switch is moved back to the start of the step in which the command arrived:
        the last telemetry time plus whole step periods.
        """
        if self.last_ts is None or command_ts <= self.last_ts:
            return command_ts
        step_ms = round(self.params.step_s * 1000)
        return command_ts - (command_ts - self.last_ts) % step_ms

    def handle_pump_command(self, command: PumpCommand) -> None:
        """Queue a pump switch at the time the tank applies it."""
        effective = PumpCommand(ts=self.switch_time_ms(command.ts), command=command.command)
        self.pump_events.append(effective)
        self.pump_events.sort(key=lambda event: event.ts)
        if self.detector is not None:
            self.detector.handle_pump_command(command.ts, command.command)

    def queue_alert(self, event: dt.AlertEvent, now_ms: int) -> None:
        """Wrap an alert event in the message envelope and keep it for publishing."""
        self.outbox.append(
            {
                "schema_version": SCHEMA_VERSION,
                "ts": now_ms,
                "source": SERVICE_NAME,
                "seq": self.alert_seq,
                **event.payload_fields(),
            }
        )
        self.alert_seq += 1

    def take_alerts(self) -> list[dict]:
        """Return the alerts queued since the last call."""
        alerts, self.outbox = self.outbox, []
        return alerts

    def detect(self, telemetry: Telemetry, residual: float, now_ms: int) -> str:
        """Run the fault detector on one message and return the health value."""
        if self.detector is None:
            return "OK"
        result = self.detector.update(telemetry.ts, telemetry.level_m, residual, now_ms)
        for event in result.events:
            self.queue_alert(event, now_ms)
        if result.reset_twin:
            log.info("Twin re-initialised from the next measurement after the fault cleared")
            self.level_est = None
        return self.detector.health

    def check_timeout(self, now_ms: int) -> None:
        """Queue a TELEMETRY_TIMEOUT alert when telemetry has stopped."""
        if self.detector is None:
            return
        for event in self.detector.check_timeout(now_ms):
            self.queue_alert(event, now_ms)

    def pump_segments(
        self, start_ms: int, end_ms: int, reported_state: str
    ) -> list[tuple[float, bool]]:
        """Split (start, end] into (duration_s, pump_on) pieces at pump switches."""
        state = self.pump_state or reported_state
        segments: list[tuple[float, bool]] = []
        cursor = start_ms
        pending: list[PumpCommand] = []
        for event in self.pump_events:
            if event.ts >= end_ms:
                pending.append(event)
                continue
            if event.ts > cursor:
                segments.append(((event.ts - cursor) / 1000.0, state == "ON"))
                cursor = event.ts
            state = event.command
            self.pump_state = state
        segments.append(((end_ms - cursor) / 1000.0, state == "ON"))
        self.pump_events = pending
        return segments

    def predict(self, telemetry: Telemetry) -> float:
        """Advance the estimate from the last telemetry to this one."""
        level = self.level_est
        for duration_s, pump_on in self.pump_segments(
            self.last_ts, telemetry.ts, telemetry.pump_state
        ):
            level = predict_level(
                level, duration_s, pump_on, telemetry.outflow_m3s, self.params
            )
        return level

    def correct(self, level_pred: float, level_measured: float, dt_s: float) -> None:
        """Kalman update of the level estimate and its variance."""
        prior_var = self.level_var + self.process_var_per_s2 * dt_s**2
        total_var = prior_var + self.measurement_var
        gain = prior_var / total_var if total_var > 0 else 1.0
        estimate = level_pred + gain * (level_measured - level_pred)
        self.level_est = min(max(estimate, 0.0), self.params.height_m)
        self.level_var = (1.0 - gain) * prior_var
        self.last_gain = gain

    def sensor_stuck(self) -> bool:
        """True while a STUCK_SENSOR alert is active (D-027)."""
        return self.detector is not None and dt.STUCK_SENSOR in self.detector.active

    def predict_only(self, level_pred: float, dt_s: float) -> None:
        """Keep the model prediction and ignore the frozen reading (D-027).

        The estimate then follows the mass balance with the measured outflow, which
        a stuck level sensor does not affect; its variance keeps growing.
        """
        self.level_est = level_pred
        self.level_var += self.process_var_per_s2 * dt_s**2
        self.last_gain = 0.0

    def reset(self, telemetry: Telemetry) -> None:
        """Initialise the twin from one measurement."""
        if self.last_ts is not None:
            self.pump_segments(self.last_ts, telemetry.ts, telemetry.pump_state)
        self.level_est = telemetry.level_m
        self.level_var = self.measurement_var
        self.last_gain = 1.0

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
            self.reset(telemetry)
            level_pred = telemetry.level_m
        else:
            level_pred = self.predict(telemetry)
            dt_s = (telemetry.ts - self.last_ts) / 1000.0
            if self.sensor_stuck():
                self.predict_only(level_pred, dt_s)
            else:
                self.correct(level_pred, telemetry.level_m, dt_s)

        residual = telemetry.level_m - level_pred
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
        payload["health"] = self.detect(telemetry, residual, now_ms)
        self.seq += 1
        self.missed_since_publish = 0
        return payload


def handle_message(service: TwinService, topic: str, payload: bytes) -> dict | None:
    """Route one MQTT message to the twin and return a twin/state to publish."""
    if topic == PUMP_COMMAND_TOPIC:
        command = parse_pump_command(payload)
        if command is None:
            log.warning("Ignored invalid message on %s", topic)
            return None
        service.handle_pump_command(command)
        log.info("Pump command received: %s (ts=%d)", command.command, command.ts)
        return None
    telemetry = parse_telemetry(payload)
    if telemetry is None:
        log.warning("Ignored invalid message on %s", topic)
        return None
    return service.handle_telemetry(telemetry, int(time.time() * 1000))


def log_twin_state(state: dict, gain: float) -> None:
    """Log telemetry gaps and a periodic summary of the twin state."""
    if state["missed_messages"]:
        log.warning(
            "Telemetry gap: %d message(s) missed before seq=%d",
            state["missed_messages"],
            state["telemetry_seq"],
        )
    if state["seq"] % 10 == 0:
        log.info(
            "seq=%d telemetry_seq=%d level_est=%.4f m residual=%+.4f m "
            "gain=%.3f sync_lag=%d ms",
            state["seq"],
            state["telemetry_seq"],
            state["level_est_m"],
            state["residual_m"],
            gain,
            state["sync_lag_ms"],
        )


def log_alerts(alerts: list[dict]) -> None:
    for alert in alerts:
        level = logging.WARNING if alert["state"] == "RAISED" else logging.INFO
        log.log(level, "Alert %s %s %s", alert["type"], alert["state"], alert["evidence"])


def publish_alerts(client: mqtt.Client, service: TwinService) -> None:
    """Publish the queued alerts with QoS 1 (CONTRACT 2)."""
    alerts = service.take_alerts()
    for alert in alerts:
        encoded = json.dumps(alert, separators=(",", ":"), allow_nan=False)
        client.publish(ALERTS_TOPIC, encoded, qos=ALERTS_QOS)
    log_alerts(alerts)


def make_message_handler(service: TwinService, lock: threading.Lock) -> runtime.MessageHandler:
    """Return the MQTT message handler of the twin service."""

    def on_message(client: mqtt.Client, topic: str, payload: bytes) -> None:
        with lock:
            state = handle_message(service, topic, payload)
            if state is not None:
                encoded = json.dumps(state, separators=(",", ":"), allow_nan=False)
                client.publish(TWIN_STATE_TOPIC, encoded, qos=TWIN_STATE_QOS)
                log_twin_state(state, service.last_gain)
            publish_alerts(client, service)

    return on_message


def make_timeout_check(service: TwinService, lock: threading.Lock) -> runtime.PeriodicAction:
    """Return the periodic TELEMETRY_TIMEOUT check, which also runs without messages."""

    def check(client: mqtt.Client) -> None:
        with lock:
            service.check_timeout(int(time.time() * 1000))
            publish_alerts(client, service)

    return check


def main() -> int:
    """Entry point of the twin service."""
    runtime.configure_logging()
    config_path = Path(os.environ.get("CONFIG_PATH", DEFAULT_CONFIG_PATH))
    try:
        params = load_tank_params(config_path)
        detection_params = dt.load_detection_params(config_path)
        settings = load_runtime_settings()
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
        log.exception("Startup failed")
        return 1
    log.info(
        "Tank %s: area=%.3f m2 inflow=%.4f m3/s pump=%.4f m3/s from %s",
        params.tank_id,
        params.area_m2,
        params.inflow_nominal_m3s,
        params.pump_flow_m3s,
        config_path,
    )
    log.info("Fault detection (D-027): %s", detection_params)
    service = TwinService(params, dt.FaultDetector(detection_params))
    lock = threading.Lock()
    runtime.run_mqtt_service(
        settings,
        [(TELEMETRY_TOPIC, TELEMETRY_QOS), (PUMP_COMMAND_TOPIC, PUMP_COMMAND_QOS)],
        make_message_handler(service, lock),
        log,
        periodic=(TIMEOUT_CHECK_INTERVAL_S, make_timeout_check(service, lock)),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
