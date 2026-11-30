"""Hysteresis-based pump control service.

Subscribes to ``tank/telemetry`` and publishes ``pump/command`` whenever the
measured level crosses a hysteresis threshold (CONTRACT.md v0.1).
"""

from __future__ import annotations

import json
import logging
import math
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt
import yaml
from wt_common import runtime
from wt_common.runtime import RuntimeSettings

SERVICE_NAME = "control"
SCHEMA_VERSION = "0.1"
TELEMETRY_TOPIC = "tank/telemetry"
PUMP_COMMAND_TOPIC = "pump/command"
TELEMETRY_QOS = 0
PUMP_COMMAND_QOS = 1
PUMP_STATES = ("ON", "OFF")
COMMAND_RETRY_S = 5.0
MAX_TELEMETRY_AGE_S = 3.0
GAP_WARNING_S = 5.0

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
    ts: int | None = None


def load_thresholds(path: Path) -> Thresholds:
    """Read the hysteresis thresholds from the shared parameter file."""
    with path.open(encoding="utf-8") as handle:
        config = yaml.safe_load(handle)
    control = config["control"]
    thresholds = Thresholds(
        low_m=float(control["low_threshold_m"]),
        high_m=float(control["high_threshold_m"]),
    )
    if thresholds.low_m >= thresholds.high_m:
        raise ValueError("low_threshold_m must be lower than high_threshold_m")
    return thresholds


def load_runtime_settings() -> RuntimeSettings:
    """Read the D-014 runtime settings of this service."""
    return runtime.load_runtime_settings(SERVICE_NAME, ENV_FILE)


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
    ts = message.get("ts")
    if isinstance(level, bool) or not isinstance(level, (int, float)):
        return None
    if not math.isfinite(level) or state not in PUMP_STATES:
        return None
    if isinstance(ts, bool) or not isinstance(ts, int):
        ts = None
    return Telemetry(
        seq=message.get("seq"), level_m=float(level), pump_state=state, ts=ts
    )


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
        self.last_ts: int | None = None

    def is_usable(self, telemetry: Telemetry, now: float) -> bool:
        """Reject duplicate, out-of-order and stale telemetry."""
        if telemetry.ts is None:
            return True
        if self.last_ts is not None and telemetry.ts <= self.last_ts:
            log.debug("Ignored old or duplicate telemetry seq=%s", telemetry.seq)
            return False
        age_s = now - telemetry.ts / 1000.0
        if age_s > MAX_TELEMETRY_AGE_S:
            log.warning(
                "Ignored stale telemetry seq=%s (%.1f s old)", telemetry.seq, age_s
            )
            return False
        if self.last_ts is not None:
            gap_s = (telemetry.ts - self.last_ts) / 1000.0
            if gap_s > GAP_WARNING_S:
                log.warning("Telemetry resumed after a gap of %.1f s", gap_s)
        self.last_ts = telemetry.ts
        return True

    def handle_telemetry(self, telemetry: Telemetry, now: float) -> dict | None:
        """Return the pump command payload to publish, or None."""
        if not self.is_usable(telemetry, now):
            return None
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


def make_message_handler(service: ControlService) -> runtime.MessageHandler:
    """Return the MQTT message handler of the control service."""

    def handle_message(client: mqtt.Client, topic: str, payload: bytes) -> None:
        telemetry = parse_telemetry(payload)
        if telemetry is None:
            log.warning("Ignored invalid message on %s", topic)
            return
        command = service.handle_telemetry(telemetry, time.time())
        if command is None:
            return
        encoded = json.dumps(command, separators=(",", ":"), allow_nan=False)
        client.publish(PUMP_COMMAND_TOPIC, encoded, qos=PUMP_COMMAND_QOS)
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

    return handle_message


def main() -> int:
    """Entry point of the control service."""
    runtime.configure_logging()
    config_path = Path(os.environ.get("CONFIG_PATH", DEFAULT_CONFIG_PATH))
    try:
        thresholds = load_thresholds(config_path)
        settings = load_runtime_settings()
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
        log.exception("Startup failed")
        return 1
    log.info(
        "Thresholds low=%.3f m high=%.3f m from %s",
        thresholds.low_m,
        thresholds.high_m,
        config_path,
    )
    runtime.run_mqtt_service(
        settings,
        [(TELEMETRY_TOPIC, TELEMETRY_QOS)],
        make_message_handler(ControlService(thresholds)),
        log,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
