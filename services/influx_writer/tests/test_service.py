from __future__ import annotations

import json

import pytest

from influx_writer.config import RuntimeSettings
from influx_writer.service import MessageHandler, StatsCounter

BASE_ENV = {"INFLUX_TOKEN": "token", "INFLUX_ORG": "n22", "INFLUX_BUCKET": "water_tank"}


class ListSink:
    def __init__(self) -> None:
        self.points: list[dict] = []

    def write(self, point: dict) -> None:
        self.points.append(point)


def test_handler_writes_valid_and_counts_rejected():
    sink = ListSink()
    stats = StatsCounter()
    handler = MessageHandler(sink, stats)
    valid = json.dumps({"schema_version": "0.1", "ts": 1, "source": "sim", "seq": 0, "level_m": 1.0}).encode()
    handler.handle("tank/telemetry", valid, received_ms=5)
    handler.handle("tank/telemetry", b"broken", received_ms=6)
    snapshot = stats.snapshot()
    assert len(sink.points) == 1
    assert (snapshot.received, snapshot.queued, snapshot.rejected) == (2, 1, 1)


def test_settings_defaults():
    settings = RuntimeSettings.from_env(BASE_ENV)
    assert settings.mqtt_host == "localhost"
    assert settings.mqtt_port == 1883
    assert settings.client_id == "influx_writer"
    assert settings.influx_url == "http://localhost:8086"
    assert settings.flush_interval_ms == 1000
    assert settings.duration_s == 0


@pytest.mark.parametrize("missing", ["INFLUX_TOKEN", "INFLUX_ORG", "INFLUX_BUCKET"])
def test_settings_require_influx_values(missing):
    env = {key: value for key, value in BASE_ENV.items() if key != missing}
    with pytest.raises(ValueError, match=missing):
        RuntimeSettings.from_env(env)


@pytest.mark.parametrize(
    "key,value",
    [("MQTT_PORT", "abc"), ("STATS_INTERVAL_S", "0"), ("RUN_DURATION_S", "-1"), ("INFLUX_FLUSH_INTERVAL_MS", "x")],
)
def test_settings_reject_invalid_numbers(key, value):
    with pytest.raises(ValueError, match=key):
        RuntimeSettings.from_env({**BASE_ENV, key: value})
