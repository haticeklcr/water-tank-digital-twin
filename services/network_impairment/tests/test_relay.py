import threading
import time
from dataclasses import dataclass, field

import pytest

from impairment.config import RuntimeSettings
from impairment.relay import TOPIC_OUT, PassThroughPolicy, Relay


@dataclass
class FakePublisher:
    messages: list = field(default_factory=list)
    event: threading.Event = field(default_factory=threading.Event)

    def publish(self, topic, payload, qos=0, retain=False):
        self.messages.append((topic, payload, qos, retain))
        self.event.set()


class DropAll:
    def plan(self):
        return None


class FixedDelay:
    def __init__(self, seconds):
        self.seconds = seconds

    def plan(self):
        return self.seconds


RAW = b'{"schema_version":"0.1","ts":1,"source":"simulator","seq":7,"tank_id":"tank-1","level_m":1.0,"outflow_m3s":0.006,"pump_state":"OFF"}'


def test_pass_through_forwards_identical_payload_to_delivered_topic():
    publisher = FakePublisher()
    relay = Relay(publisher)
    relay.on_raw_message(RAW)
    assert publisher.messages == [(TOPIC_OUT, RAW, 0, False)]
    assert relay.snapshot().forwarded == 1


def test_default_policy_is_pass_through():
    assert PassThroughPolicy().plan() == 0.0


def test_order_is_preserved_without_impairment():
    publisher = FakePublisher()
    relay = Relay(publisher)
    payloads = [RAW.replace(b'"seq":7', f'"seq":{i}'.encode()) for i in range(50)]
    for payload in payloads:
        relay.on_raw_message(payload)
    assert [m[1] for m in publisher.messages] == payloads


def test_policy_returning_none_drops_message():
    publisher = FakePublisher()
    relay = Relay(publisher, DropAll())
    relay.on_raw_message(RAW)
    assert publisher.messages == []
    stats = relay.snapshot()
    assert (stats.received, stats.forwarded, stats.dropped) == (1, 0, 1)


def test_policy_delay_postpones_forwarding():
    publisher = FakePublisher()
    relay = Relay(publisher, FixedDelay(0.2))
    start = time.monotonic()
    relay.on_raw_message(RAW)
    assert publisher.messages == []
    assert publisher.event.wait(2.0)
    assert time.monotonic() - start >= 0.19
    assert publisher.messages[0][1] == RAW


def test_settings_defaults_and_validation():
    settings = RuntimeSettings.from_env({})
    assert (settings.mqtt_host, settings.mqtt_port, settings.client_id) == ("localhost", 1883, "network_impairment")
    with pytest.raises(ValueError):
        RuntimeSettings.from_env({"MQTT_PORT": "x"})
    with pytest.raises(ValueError):
        RuntimeSettings.from_env({"STATS_INTERVAL_S": "0"})
    assert RuntimeSettings.from_env({"RUN_DURATION_S": "20"}).duration_s == 20.0
    with pytest.raises(ValueError):
        RuntimeSettings.from_env({"RUN_DURATION_S": "-5"})
