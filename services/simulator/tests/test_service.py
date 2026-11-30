import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from simulator.config import RuntimeSettings, load_config
from simulator.messages import parse_pump_command
from simulator.service import SimulatorService

REPO_ROOT = Path(__file__).resolve().parents[3]
SHARED_CONFIG = REPO_ROOT / "config" / "tank_params.yaml"
SAMPLES = REPO_ROOT / "samples"


@dataclass
class FakePublisher:
    messages: list = field(default_factory=list)

    def publish(self, topic, payload, qos=0, retain=False):
        self.messages.append((topic, json.loads(payload), qos))


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture
def service():
    clock = FakeClock()
    publisher = FakePublisher()
    svc = SimulatorService(
        load_config(SHARED_CONFIG),
        publisher,
        clock=clock,
        wall_clock_ms=lambda: 1_800_000_000_000 + int(clock.now * 1000),
        sleep=clock.sleep,
    )
    return svc, publisher, clock


def first_sample(name):
    with (SAMPLES / name).open(encoding="utf-8") as handle:
        return json.loads(handle.readline())


def test_each_tick_publishes_telemetry_and_groundtruth_with_same_seq(service):
    svc, publisher, _ = service
    for _ in range(3):
        svc.tick()
    topics = [m[0] for m in publisher.messages]
    assert topics == ["tank/telemetry/raw", "tank/groundtruth"] * 3
    for i in range(3):
        telemetry = publisher.messages[2 * i][1]
        groundtruth = publisher.messages[2 * i + 1][1]
        assert telemetry["seq"] == groundtruth["seq"] == groundtruth["telemetry_seq"] == i
        assert telemetry["ts"] == groundtruth["ts"]


def test_qos_levels_follow_contract(service):
    svc, publisher, _ = service
    svc.tick()
    qos = {m[0]: m[2] for m in publisher.messages}
    assert qos == {"tank/telemetry/raw": 0, "tank/groundtruth": 1}


def test_payload_fields_match_contract_samples(service):
    svc, publisher, _ = service
    svc.tick()
    telemetry = publisher.messages[0][1]
    groundtruth = publisher.messages[1][1]
    assert list(telemetry) == list(first_sample("telemetry.jsonl"))
    assert list(groundtruth) == list(first_sample("groundtruth.jsonl"))
    assert telemetry["source"] == groundtruth["source"] == "simulator"
    assert telemetry["schema_version"] == "0.1"


def test_pump_command_is_applied_on_next_tick(service):
    svc, publisher, _ = service
    command = (SAMPLES / "pump_command.jsonl").read_text(encoding="utf-8").splitlines()[0]
    svc.handle_pump_command(command.encode())
    svc.tick()
    groundtruth = publisher.messages[1][1]
    assert groundtruth["pump_state"] == "ON"
    assert groundtruth["pump_flow_m3s"] == pytest.approx(0.010)


def test_invalid_pump_commands_are_ignored(service):
    svc, publisher, _ = service
    for bad in [b"not json", b"[]", b'{"command": "MAYBE"}', b'{"cmd": "ON"}']:
        svc.handle_pump_command(bad)
    svc.tick()
    assert publisher.messages[1][1]["pump_state"] == "OFF"


@pytest.mark.parametrize("raw, expected", [(b'{"command":"ON"}', "ON"), ('{"command":"OFF"}', "OFF")])
def test_parse_pump_command(raw, expected):
    assert parse_pump_command(raw) == expected


def test_run_keeps_fixed_rate_and_stops_after_duration(service):
    svc, publisher, clock = service
    steps = svc.run(duration_s=10)
    assert steps == 10
    timestamps = [m[1]["ts"] for m in publisher.messages if m[0] == "tank/telemetry/raw"]
    assert [b - a for a, b in zip(timestamps, timestamps[1:])] == [1000] * 9


def test_level_evolves_in_published_groundtruth(service):
    svc, publisher, _ = service
    svc.run(duration_s=5)
    levels = [m[1]["level_m"] for m in publisher.messages if m[0] == "tank/groundtruth"]
    assert levels == sorted(levels, reverse=True)
    assert levels[-1] < 1.0


def test_duration_setting_is_parsed():
    assert RuntimeSettings.from_env({"SIM_DURATION_S": "20"}).duration_s == 20.0
    assert RuntimeSettings.from_env({}).duration_s == 0.0
    with pytest.raises(ValueError):
        RuntimeSettings.from_env({"SIM_DURATION_S": "-1"})
