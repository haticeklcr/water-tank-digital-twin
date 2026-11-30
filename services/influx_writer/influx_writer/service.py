"""MQTT subscriber that stores every contract topic in InfluxDB."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Protocol

import paho.mqtt.client as mqtt
from influxdb_client import InfluxDBClient, WriteOptions
from influxdb_client.client.write_api import WriteApi, WritePrecision

from influx_writer.config import RuntimeSettings
from influx_writer.mapping import TOPIC_QOS, MessageError, to_point

log = logging.getLogger("influx_writer")

BATCH_SIZE = 500


def _line_count(data: str | bytes) -> int:
    text = data.decode("utf-8") if isinstance(data, bytes) else data
    return len([line for line in text.splitlines() if line.strip()])


class PointSink(Protocol):
    def write(self, point: dict[str, Any]) -> None: ...


@dataclass
class WriterStats:
    received: int = 0
    queued: int = 0
    rejected: int = 0
    written: int = 0
    write_errors: int = 0


class StatsCounter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stats = WriterStats()

    def add(self, name: str, amount: int = 1) -> None:
        with self._lock:
            setattr(self._stats, name, getattr(self._stats, name) + amount)

    def snapshot(self) -> WriterStats:
        with self._lock:
            return WriterStats(**vars(self._stats))


class MessageHandler:
    def __init__(self, sink: PointSink, stats: StatsCounter) -> None:
        self._sink = sink
        self._stats = stats

    def handle(self, topic: str, payload: bytes, received_ms: int | None = None) -> None:
        self._stats.add("received")
        if received_ms is None:
            received_ms = int(time.time() * 1000)
        try:
            point = to_point(topic, payload, received_ms)
        except MessageError as exc:
            self._stats.add("rejected")
            log.warning("Rejected message on %s: %s", topic, exc)
            return
        self._sink.write(point)
        self._stats.add("queued")


class InfluxSink:
    def __init__(self, settings: RuntimeSettings, stats: StatsCounter) -> None:
        self._settings = settings
        self._stats = stats
        self._client = InfluxDBClient(url=settings.influx_url, token=settings.influx_token, org=settings.influx_org)
        self._write_api: WriteApi = self._client.write_api(
            write_options=WriteOptions(batch_size=BATCH_SIZE, flush_interval=settings.flush_interval_ms),
            success_callback=self._on_success,
            error_callback=self._on_error,
            retry_callback=self._on_retry,
        )

    def wait_until_ready(self, timeout_s: float, stop: threading.Event) -> bool:
        deadline = time.monotonic() + timeout_s
        while not stop.is_set():
            if self._client.ping():
                log.info("InfluxDB reachable at %s", self._settings.influx_url)
                return True
            if time.monotonic() >= deadline:
                return False
            log.info("Waiting for InfluxDB at %s", self._settings.influx_url)
            stop.wait(2)
        return False

    def write(self, point: dict[str, Any]) -> None:
        self._write_api.write(
            bucket=self._settings.influx_bucket,
            org=self._settings.influx_org,
            record=point,
            write_precision=WritePrecision.NS,
        )

    def close(self) -> None:
        self._write_api.close()
        self._client.close()

    def _on_success(self, conf: tuple[str, str, str], data: str | bytes) -> None:
        self._stats.add("written", _line_count(data))

    def _on_error(self, conf: tuple[str, str, str], data: str | bytes, exception: Exception) -> None:
        self._stats.add("write_errors", _line_count(data))
        log.error("Failed to write batch to InfluxDB: %s", exception)

    def _on_retry(self, conf: tuple[str, str, str], data: str | bytes, exception: Exception) -> None:
        log.warning("Retrying InfluxDB write: %s", exception)


def create_client(settings: RuntimeSettings, handler: MessageHandler) -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=settings.client_id)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("Connection to broker refused: %s", reason_code)
            return
        log.info("Connected to %s:%d as '%s'", settings.mqtt_host, settings.mqtt_port, settings.client_id)
        client.subscribe([(topic, qos) for topic, qos in TOPIC_QOS.items()])

    def on_disconnect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.warning("Disconnected from broker (%s); reconnecting", reason_code)
        else:
            log.info("Disconnected from broker")

    def on_message(client, userdata, message):
        if message.topic in TOPIC_QOS:
            handler.handle(message.topic, message.payload)

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    return client
