import json
import random
import statistics
import threading
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from impairment.config import RuntimeSettings, load_initial_config, parse_initial_config
from impairment.network import ImpairmentModel, NetworkSettings, make_rng
from impairment.relay import TOPIC_OUT, Relay


@dataclass
class FakePublisher:
    messages: list = field(default_factory=list)
    event: threading.Event = field(default_factory=threading.Event)

    def publish(self, topic, payload, qos=0, retain=False):
        self.messages.append((topic, payload, qos, retain))
        self.event.set()


class FakeClock:
    def __init__(self, start=100.0):
        self.t = start

    def now(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


def raw(seq):
    return json.dumps(
        {
            "schema_version": "0.1",
            "ts": 1000 + seq,
            "source": "simulator",
            "seq": seq,
            "tank_id": "tank-1",
            "level_m": 1.0,
            "outflow_m3s": 0.006,
            "pump_state": "OFF",
        },
        separators=(",", ":"),
    ).encode()


def config_payload(**fields):
    body = {"schema_version": "0.1", "ts": 1, "source": "fault_injection", "seq": 0}
    body.update(fields)
    return json.dumps(body).encode()


def make_relay(settings=None, seed=1):
    publisher = FakePublisher()
    clock = FakeClock()
    model = ImpairmentModel(settings if settings is not None else NetworkSettings(), make_rng(seed))
    relay = Relay(publisher, model, clock)
    return relay, publisher, clock


def run_stream(settings, count, seed=1, period_s=1.0):
    relay, publisher, clock = make_relay(settings, seed)
    for seq in range(count):
        relay.on_raw_message(raw(seq))
        clock.advance(period_s)
    clock.advance(10.0)
    relay.release_due()
    return relay, publisher


def test_default_settings_forward_identical_payload_immediately():
    relay, publisher, _ = make_relay()
    relay.on_raw_message(raw(7))
    assert relay.release_due() == 1
    assert publisher.messages == [(TOPIC_OUT, raw(7), 0, False)]
    stats = relay.snapshot()
    assert (stats.received, stats.forwarded, stats.dropped, stats.queued) == (1, 1, 0, 0)


def test_fixed_delay_holds_message_until_due():
    relay, publisher, clock = make_relay(NetworkSettings(delay_ms=200))
    relay.on_raw_message(raw(1))
    clock.advance(0.199)
    assert relay.release_due() == 0
    assert relay.snapshot().queued == 1
    clock.advance(0.001)
    assert relay.release_due() == 1
    assert publisher.messages[0][1] == raw(1)


def test_full_loss_drops_every_message():
    relay, publisher = run_stream(NetworkSettings(loss_pct=100.0), 50)
    assert publisher.messages == []
    stats = relay.snapshot()
    assert (stats.received, stats.dropped, stats.forwarded) == (50, 50, 0)


def test_loss_rate_matches_setting():
    n = 20000
    relay, _ = run_stream(NetworkSettings(loss_pct=10.0), n)
    rate = relay.snapshot().dropped / n
    assert abs(rate - 0.10) < 3 * (0.10 * 0.90 / n) ** 0.5


def test_jitter_stays_within_range_and_is_centred():
    model = ImpairmentModel(NetworkSettings(delay_ms=200, jitter_ms=50), make_rng(3))
    delays_ms = [(model.schedule(float(i)) - float(i)) * 1000.0 for i in range(5000)]
    assert min(delays_ms) >= 150.0 - 1e-9
    assert max(delays_ms) <= 250.0 + 1e-9
    assert abs(statistics.mean(delays_ms) - 200.0) < 2.0


def test_negative_delay_is_clamped_to_zero():
    model = ImpairmentModel(NetworkSettings(delay_ms=10, jitter_ms=100), make_rng(5))
    delays = [model.schedule(float(i)) - float(i) for i in range(2000)]
    assert min(delays) == 0.0
    assert max(delays) <= 0.110 + 1e-9


def test_order_is_preserved_when_jitter_exceeds_spacing():
    relay, publisher = run_stream(NetworkSettings(delay_ms=500, jitter_ms=500), 300, period_s=0.05)
    seqs = [json.loads(m[1])["seq"] for m in publisher.messages]
    assert seqs == sorted(seqs)
    assert len(seqs) == 300


def test_same_seed_gives_same_outcome_and_different_seed_differs():
    settings = NetworkSettings(delay_ms=200, jitter_ms=50, loss_pct=20.0)
    first = [m[1] for m in run_stream(settings, 200, seed=42)[1].messages]
    second = [m[1] for m in run_stream(settings, 200, seed=42)[1].messages]
    other = [m[1] for m in run_stream(settings, 200, seed=43)[1].messages]
    assert first == second
    assert first != other


def test_rng_stream_is_independent_of_simulator_stream():
    assert make_rng(42).random() != random.Random(42).random()


def test_config_message_applies_to_later_messages_only():
    relay, publisher, clock = make_relay(NetworkSettings(delay_ms=1000))
    relay.on_raw_message(raw(1))
    assert relay.on_config_message(config_payload(delay_ms=0, jitter_ms=0, loss_pct=0.0))
    relay.on_raw_message(raw(2))
    assert relay.release_due() == 0
    assert relay.snapshot().queued == 2
    clock.advance(1.0)
    assert relay.release_due() == 2
    seqs = [json.loads(m[1])["seq"] for m in publisher.messages]
    assert seqs == [1, 2]
    assert relay.settings == NetworkSettings(0, 0, 0.0)


@pytest.mark.parametrize(
    "payload",
    [
        b"not json",
        b"[1, 2]",
        config_payload(jitter_ms=0, loss_pct=0.0),
        config_payload(delay_ms=-1, jitter_ms=0, loss_pct=0.0),
        config_payload(delay_ms=10.5, jitter_ms=0, loss_pct=0.0),
        config_payload(delay_ms=True, jitter_ms=0, loss_pct=0.0),
        config_payload(delay_ms=10, jitter_ms="5", loss_pct=0.0),
        config_payload(delay_ms=10, jitter_ms=0, loss_pct=101.0),
        b'{"delay_ms": 10, "jitter_ms": 0, "loss_pct": NaN}',
    ],
)
def test_invalid_config_is_ignored_and_previous_settings_kept(payload):
    relay, _, _ = make_relay(NetworkSettings(delay_ms=200, jitter_ms=20, loss_pct=5.0))
    assert relay.on_config_message(payload) is False
    assert relay.settings == NetworkSettings(200, 20, 5.0)
    stats = relay.snapshot()
    assert (stats.config_applied, stats.config_rejected) == (0, 1)


def test_config_accepts_integral_floats_and_ignores_unknown_fields():
    relay, _, _ = make_relay()
    assert relay.on_config_message(config_payload(delay_ms=200.0, jitter_ms=50, loss_pct=5, extra="x"))
    assert relay.settings == NetworkSettings(200, 50, 5.0)


def test_run_loop_releases_with_real_clock_and_stops():
    publisher = FakePublisher()
    relay = Relay(publisher, ImpairmentModel(NetworkSettings(delay_ms=100), make_rng(1)))
    worker = threading.Thread(target=relay.run, daemon=True)
    worker.start()
    relay.on_raw_message(raw(1))
    assert publisher.event.wait(2.0)
    relay.stop()
    worker.join(timeout=2.0)
    assert not worker.is_alive()
    assert relay.snapshot().forwarded == 1


def test_initial_config_from_shared_parameters(tmp_path):
    path = tmp_path / "tank_params.yaml"
    path.write_text(
        "simulation:\n  random_seed: 42\nnetwork:\n  delay_ms: 0\n  jitter_ms: 0\n  loss_pct: 0.0\n",
        encoding="utf-8",
    )
    initial = load_initial_config(path)
    assert initial.random_seed == 42
    assert initial.network == NetworkSettings(0, 0, 0.0)
    with pytest.raises(ValueError):
        parse_initial_config({"simulation": {"random_seed": 42}})
    with pytest.raises(ValueError):
        parse_initial_config({"network": {"delay_ms": 0, "jitter_ms": 0, "loss_pct": 0.0}, "simulation": {}})


def test_repository_tank_parameters_are_valid():
    path = Path(__file__).resolve().parents[3] / "config" / "tank_params.yaml"
    initial = load_initial_config(path)
    assert initial.network == NetworkSettings(0, 0, 0.0)


def test_settings_defaults_and_validation():
    settings = RuntimeSettings.from_env({})
    assert (settings.mqtt_host, settings.mqtt_port, settings.client_id) == ("localhost", 1883, "network_impairment")
    assert settings.random_seed is None
    assert str(settings.config_path).replace("\\", "/") == "/app/config/tank_params.yaml"
    assert RuntimeSettings.from_env({"RANDOM_SEED": "211"}).random_seed == 211
    assert RuntimeSettings.from_env({"RUN_DURATION_S": "20"}).duration_s == 20.0
    for env in ({"MQTT_PORT": "x"}, {"STATS_INTERVAL_S": "0"}, {"RUN_DURATION_S": "-5"}, {"RANDOM_SEED": "abc"}):
        with pytest.raises(ValueError):
            RuntimeSettings.from_env(env)
