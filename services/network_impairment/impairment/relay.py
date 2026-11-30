"""Relay from tank/telemetry/raw to tank/telemetry with delay, jitter and loss from network/config."""

from __future__ import annotations

import heapq
import json
import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Protocol

import paho.mqtt.client as mqtt

from impairment.config import RuntimeSettings
from impairment.network import ImpairmentModel, NetworkSettings

log = logging.getLogger("network_impairment")

TOPIC_IN = "tank/telemetry/raw"
TOPIC_OUT = "tank/telemetry"
TOPIC_CONFIG = "network/config"
QOS_TELEMETRY = 0
QOS_CONFIG = 1
IDLE_WAIT_S = 0.5


class Publisher(Protocol):
    def publish(self, topic: str, payload: Any, qos: int = 0, retain: bool = False) -> Any: ...


class Clock(Protocol):
    def now(self) -> float: ...


class MonotonicClock:
    def now(self) -> float:
        return time.monotonic()


@dataclass
class RelayStats:
    received: int = 0
    forwarded: int = 0
    dropped: int = 0
    queued: int = 0
    config_applied: int = 0
    config_rejected: int = 0

    def describe(self) -> str:
        return (
            f"received={self.received} forwarded={self.forwarded} dropped={self.dropped} "
            f"queued={self.queued} config_applied={self.config_applied} config_rejected={self.config_rejected}"
        )


class Relay:
    def __init__(self, publisher: Publisher, model: ImpairmentModel, clock: Clock | None = None) -> None:
        self._publisher = publisher
        self._model = model
        self._clock = clock if clock is not None else MonotonicClock()
        self._cond = threading.Condition()
        self._queue: list[tuple[float, int, bytes]] = []
        self._order = 0
        self._stopped = False
        self._stats = RelayStats()

    @property
    def settings(self) -> NetworkSettings:
        with self._cond:
            return self._model.settings

    def on_raw_message(self, payload: bytes) -> None:
        with self._cond:
            self._stats.received += 1
            release_s = self._model.schedule(self._clock.now())
            if release_s is None:
                self._stats.dropped += 1
                return
            heapq.heappush(self._queue, (release_s, self._order, payload))
            self._order += 1
            self._cond.notify()

    def on_config_message(self, payload: bytes) -> bool:
        try:
            message = json.loads(payload.decode("utf-8"))
            settings = NetworkSettings.from_mapping(message)
        except (UnicodeDecodeError, ValueError) as exc:
            with self._cond:
                self._stats.config_rejected += 1
            log.warning("Ignored invalid %s message: %s", TOPIC_CONFIG, exc)
            return False
        with self._cond:
            self._model.update(settings)
            self._stats.config_applied += 1
        log.info(
            "Network settings applied: %s (source=%s, seq=%s)",
            settings.describe(),
            message.get("source"),
            message.get("seq"),
        )
        return True

    def release_due(self) -> int:
        with self._cond:
            now = self._clock.now()
            due: list[bytes] = []
            while self._queue and self._queue[0][0] <= now:
                due.append(heapq.heappop(self._queue)[2])
        for payload in due:
            self._publisher.publish(TOPIC_OUT, payload, qos=QOS_TELEMETRY)
        with self._cond:
            self._stats.forwarded += len(due)
        return len(due)

    def run(self) -> None:
        while True:
            self.release_due()
            with self._cond:
                if self._stopped:
                    return
                if self._queue:
                    wait_s = max(0.0, self._queue[0][0] - self._clock.now())
                    self._cond.wait(min(wait_s, IDLE_WAIT_S))
                else:
                    self._cond.wait(IDLE_WAIT_S)

    def stop(self) -> None:
        with self._cond:
            self._stopped = True
            self._cond.notify_all()

    def snapshot(self) -> RelayStats:
        with self._cond:
            return RelayStats(
                received=self._stats.received,
                forwarded=self._stats.forwarded,
                dropped=self._stats.dropped,
                queued=len(self._queue),
                config_applied=self._stats.config_applied,
                config_rejected=self._stats.config_rejected,
            )


def create_client(settings: RuntimeSettings, relay_ref: dict[str, Relay], subscribed: threading.Event) -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=settings.client_id)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("Connection to broker refused: %s", reason_code)
            return
        log.info("Connected to %s:%d as '%s'", settings.mqtt_host, settings.mqtt_port, settings.client_id)
        client.subscribe([(TOPIC_CONFIG, QOS_CONFIG), (TOPIC_IN, QOS_TELEMETRY)])

    def on_subscribe(client, userdata, mid, reason_code_list, properties):
        failures = [code for code in reason_code_list if code.is_failure]
        if failures:
            log.error("Subscription refused by broker: %s", failures)
            return
        log.info("Subscribed to %s and %s", TOPIC_CONFIG, TOPIC_IN)
        subscribed.set()

    def on_disconnect(client, userdata, flags, reason_code, properties):
        subscribed.clear()
        if reason_code.is_failure:
            log.warning("Disconnected from broker (%s); reconnecting", reason_code)
        else:
            log.info("Disconnected from broker")

    def on_message(client, userdata, message):
        relay = relay_ref["relay"]
        if message.topic == TOPIC_IN:
            relay.on_raw_message(message.payload)
        elif message.topic == TOPIC_CONFIG:
            relay.on_config_message(message.payload)

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    return client
