"""Relay from tank/telemetry/raw to tank/telemetry with a pluggable impairment policy."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any, Protocol

import paho.mqtt.client as mqtt

from impairment.config import RuntimeSettings

log = logging.getLogger("network_impairment")

TOPIC_IN = "tank/telemetry/raw"
TOPIC_OUT = "tank/telemetry"
QOS = 0


class Publisher(Protocol):
    def publish(self, topic: str, payload: Any, qos: int = 0, retain: bool = False) -> Any: ...


class ImpairmentPolicy(Protocol):
    def plan(self) -> float | None:
        """Return the delay in seconds before forwarding, or None to drop the message."""
        ...


class PassThroughPolicy:
    def plan(self) -> float | None:
        return 0.0


@dataclass
class RelayStats:
    received: int = 0
    forwarded: int = 0
    dropped: int = 0


class Relay:
    def __init__(self, publisher: Publisher, policy: ImpairmentPolicy | None = None) -> None:
        self._publisher = publisher
        self._policy = policy if policy is not None else PassThroughPolicy()
        self._lock = threading.Lock()
        self.stats = RelayStats()

    def on_raw_message(self, payload: bytes) -> None:
        with self._lock:
            self.stats.received += 1
        delay_s = self._policy.plan()
        if delay_s is None:
            with self._lock:
                self.stats.dropped += 1
            return
        if delay_s > 0:
            timer = threading.Timer(delay_s, self._forward, args=(payload,))
            timer.daemon = True
            timer.start()
        else:
            self._forward(payload)

    def snapshot(self) -> RelayStats:
        with self._lock:
            return RelayStats(self.stats.received, self.stats.forwarded, self.stats.dropped)

    def _forward(self, payload: bytes) -> None:
        self._publisher.publish(TOPIC_OUT, payload, qos=QOS)
        with self._lock:
            self.stats.forwarded += 1


def create_client(settings: RuntimeSettings, relay_ref: dict[str, Relay], connected: threading.Event) -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=settings.client_id)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("Connection to broker refused: %s", reason_code)
            return
        log.info("Connected to %s:%d as '%s'", settings.mqtt_host, settings.mqtt_port, settings.client_id)
        client.subscribe(TOPIC_IN, qos=QOS)
        connected.set()

    def on_disconnect(client, userdata, flags, reason_code, properties):
        connected.clear()
        if reason_code.is_failure:
            log.warning("Disconnected from broker (%s); reconnecting", reason_code)
        else:
            log.info("Disconnected from broker")

    def on_message(client, userdata, message):
        if message.topic == TOPIC_IN:
            relay_ref["relay"].on_raw_message(message.payload)

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    return client
