"""Runtime settings (D-014), logging and the MQTT service loop shared by twin and control."""

from __future__ import annotations

import logging
import math
import os
import signal
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import paho.mqtt.client as mqtt

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"

MessageHandler = Callable[[mqtt.Client, str, bytes], None]
PeriodicAction = Callable[[mqtt.Client], None]


@dataclass(frozen=True)
class RuntimeSettings:
    """Runtime settings defined by the D-014 convention."""

    mqtt_host: str
    mqtt_port: int
    client_id: str
    run_duration_s: float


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


def load_runtime_settings(service_name: str, env_file: Path) -> RuntimeSettings:
    """Read runtime settings from the environment or the local .env file."""
    file_values = read_env_file(env_file)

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
        client_id=setting("MQTT_CLIENT_ID", service_name),
        run_duration_s=duration,
    )


def configure_logging() -> None:
    """Log to stdout with the level from LOG_LEVEL (D-014)."""
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format=LOG_FORMAT)


def start_periodic(
    interval_s: float, action: Callable[[], None], stopped: threading.Event
) -> threading.Thread:
    """Call ``action`` every ``interval_s`` seconds in a daemon thread until ``stopped`` is set."""

    def loop() -> None:
        while not stopped.wait(interval_s):
            action()

    thread = threading.Thread(target=loop, name="periodic", daemon=True)
    thread.start()
    return thread


def run_mqtt_service(
    settings: RuntimeSettings,
    subscriptions: Sequence[tuple[str, int]],
    handle_message: MessageHandler,
    log: logging.Logger,
    periodic: tuple[float, PeriodicAction] | None = None,
) -> None:
    """Connect, subscribe and dispatch messages until stopped or RUN_DURATION_S ends.

    ``periodic`` is an optional (interval_s, action) pair; the action gets the client
    and runs in its own thread, also while no message arrives.
    """
    host, port = settings.mqtt_host, settings.mqtt_port
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, client_id=settings.client_id
    )
    client.reconnect_delay_set(min_delay=1, max_delay=10)
    topics = ", ".join(topic for topic, _ in subscriptions)

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("Connection refused: %s", reason_code)
            return
        log.info("Connected to %s:%d as '%s'", host, port, settings.client_id)
        client.subscribe(list(subscriptions))
        log.info("Subscribed to %s", topics)

    def on_disconnect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.warning("Disconnected (%s), reconnecting", reason_code)
        else:
            log.info("Disconnected")

    def on_message(client, userdata, message):
        handle_message(client, message.topic, message.payload)

    stopped = threading.Event()

    def stop(signum=None, frame=None):
        log.info("Stopping")
        stopped.set()
        client.disconnect()

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    if settings.run_duration_s > 0:
        timer = threading.Timer(settings.run_duration_s, stop)
        timer.daemon = True
        timer.start()

    if periodic is not None:
        interval_s, action = periodic
        start_periodic(interval_s, lambda: action(client), stopped)

    client.connect_async(host, port, keepalive=30)
    client.loop_forever(retry_first_connection=True)
    stopped.set()
