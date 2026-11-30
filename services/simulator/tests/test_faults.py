import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from simulator.config import RuntimeSettings, load_config, with_seed
from simulator.messages import parse_fault_command
from simulator.model import TankModel
from simulator.service import SimulatorService

REPO_ROOT = Path(__file__).resolve().parents[3]
SHARED_CONFIG = REPO_ROOT / "config" / "tank_params.yaml"
SAMPLES = REPO_ROOT / "samples"


@dataclass
class FakePublisher:
    messages: list = field(default_factory=list)

    def publish(self, topic, payload, qos=0, retain=False):
        self.messages.append((topic, json.loads(payload), qos))

    def on(self, topic):
        return [m[1] for m in self.messages if m[0] == topic]

    def clear(self):
        self.messages.clear()


@pytest.fixture
def service():
    publisher = FakePublisher()
    svc = SimulatorService(load_config(SHARED_CONFIG), publisher, wall_clock_ms=lambda: 1_800_000_000_000)
    return svc, publisher


def fault(fault_id, fault_type, action, params=None):
    payload = {
        "schema_version": "0.1", "ts": 0, "source": "test", "seq": 0,
        "fault_id": fault_id, "type": fault_type, "action": action,
    }
    if params is not None:
        payload["params"] = params
    return json.dumps(payload).encode()


def run(svc, steps):
    for _ in range(steps):
        svc.tick()


def test_leak_start_uses_config_defaults_and_emits_event(service):
    svc, pub = service
    run(svc, 5)
    svc.handle_fault_command(fault("f1", "LEAK", "START"))
    svc.tick()
    events = pub.on("faults/events")
    assert len(events) == 1
    assert events[0]["event"] == "STARTED"
    assert events[0]["telemetry_seq"] == 5
    assert pub.on("tank/groundtruth")[-1]["active_faults"] == ["LEAK"]
    run(svc, 40)
    assert pub.on("tank/groundtruth")[-1]["leak_flow_m3s"] == pytest.approx(0.002)


def test_leak_params_override_defaults(service):
    svc, pub = service
    svc.handle_fault_command(fault("f1", "LEAK", "START", {"max_rate_m3s": 0.001, "ramp_s": 0}))
    svc.tick()
    assert pub.on("tank/groundtruth")[-1]["leak_flow_m3s"] == pytest.approx(0.001)


def test_leak_stop_clears_flow_and_active_faults(service):
    svc, pub = service
    svc.handle_fault_command(fault("f1", "LEAK", "START"))
    run(svc, 10)
    svc.handle_fault_command(fault("f1", "LEAK", "STOP"))
    svc.tick()
    gt = pub.on("tank/groundtruth")[-1]
    assert gt["leak_flow_m3s"] == 0.0
    assert gt["active_faults"] == []
    assert [e["event"] for e in pub.on("faults/events")] == ["STARTED", "STOPPED"]
    assert pub.on("faults/events")[1]["telemetry_seq"] == 10


def test_stuck_sensor_freezes_telemetry_but_not_groundtruth(service):
    svc, pub = service
    svc.model.set_pump("ON")
    svc.handle_fault_command(fault("f2", "STUCK_SENSOR", "START"))
    run(svc, 20)
    measured = {m["level_m"] for m in pub.on("tank/telemetry/raw")}
    true_levels = [m["level_m"] for m in pub.on("tank/groundtruth")]
    assert len(measured) == 1
    assert true_levels[-1] - true_levels[0] > 0.1
    svc.handle_fault_command(fault("f2", "STUCK_SENSOR", "STOP"))
    run(svc, 3)
    assert pub.on("tank/telemetry/raw")[-1]["level_m"] != measured.pop()


def test_pump_failure_keeps_reported_state_but_delivers_no_flow(service):
    svc, pub = service
    svc.handle_pump_command(b'{"command": "ON"}')
    svc.handle_fault_command(fault("f3", "PUMP_FAILURE", "START"))
    svc.tick()
    gt = pub.on("tank/groundtruth")[-1]
    tel = pub.on("tank/telemetry/raw")[-1]
    assert gt["pump_state"] == tel["pump_state"] == "ON"
    assert gt["pump_flow_m3s"] == 0.0
    assert gt["active_faults"] == ["PUMP_FAILURE"]
    svc.handle_fault_command(fault("f3", "PUMP_FAILURE", "STOP"))
    svc.tick()
    assert pub.on("tank/groundtruth")[-1]["pump_flow_m3s"] == pytest.approx(0.010)


def test_several_faults_can_be_active_together(service):
    svc, pub = service
    svc.handle_fault_command(fault("a", "LEAK", "START"))
    svc.handle_fault_command(fault("b", "STUCK_SENSOR", "START"))
    svc.tick()
    assert pub.on("tank/groundtruth")[-1]["active_faults"] == ["LEAK", "STUCK_SENSOR"]
    assert len(pub.on("faults/events")) == 2
    assert [e["seq"] for e in pub.on("faults/events")] == [0, 1]


def test_duplicate_start_and_mismatched_stop_are_ignored(service):
    svc, pub = service
    svc.handle_fault_command(fault("f1", "LEAK", "START"))
    svc.handle_fault_command(fault("f9", "LEAK", "START"))
    svc.handle_fault_command(fault("other", "LEAK", "STOP"))
    svc.handle_fault_command(fault("x", "STUCK_SENSOR", "STOP"))
    svc.tick()
    assert [e["fault_id"] for e in pub.on("faults/events")] == ["f1"]
    assert pub.on("tank/groundtruth")[-1]["active_faults"] == ["LEAK"]


@pytest.mark.parametrize(
    "raw",
    [
        b"nope",
        b"[]",
        fault("", "LEAK", "START"),
        fault("f", "FIRE", "START"),
        fault("f", "LEAK", "PAUSE"),
        fault("f", "LEAK", "START", {"max_rate_m3s": "big"}),
        fault("f", "LEAK", "START", {"max_rate_m3s": -1}),
        fault("f", "PUMP_FAILURE", "START", {"delivered_flow_ratio": 1.5}),
        fault("f", "STUCK_SENSOR", "START", {"value": 1}),
    ],
)
def test_invalid_fault_commands_are_ignored(service, raw):
    svc, pub = service
    svc.handle_fault_command(raw)
    svc.tick()
    assert pub.on("faults/events") == []
    assert pub.on("tank/groundtruth")[-1]["active_faults"] == []


def test_fault_event_fields_and_qos_match_contract(service):
    svc, pub = service
    svc.handle_fault_command(fault("f1", "LEAK", "START"))
    svc.tick()
    event_msgs = [m for m in pub.messages if m[0] == "faults/events"]
    assert event_msgs[0][2] == 1
    with (SAMPLES / "faults_events.jsonl").open(encoding="utf-8") as handle:
        sample = json.loads(handle.readline())
    assert list(event_msgs[0][1]) == list(sample)
    assert event_msgs[0][1]["ts"] == pub.on("tank/telemetry/raw")[-1]["ts"]


def test_sample_fault_control_messages_parse():
    lines = (SAMPLES / "faults_control.jsonl").read_text(encoding="utf-8").splitlines()
    commands = [parse_fault_command(line) for line in lines]
    assert {c.type for c in commands} == {"LEAK", "STUCK_SENSOR", "PUMP_FAILURE"}


def test_random_seed_setting_and_override():
    assert RuntimeSettings.from_env({}).random_seed is None
    assert RuntimeSettings.from_env({"RANDOM_SEED": "211"}).random_seed == 211
    with pytest.raises(ValueError):
        RuntimeSettings.from_env({"RANDOM_SEED": "abc"})
    config = load_config(SHARED_CONFIG)
    assert with_seed(config, None) is config
    assert with_seed(config, 211).simulation.random_seed == 211


def test_different_seeds_give_different_reproducible_trajectories():
    config = load_config(SHARED_CONFIG)
    a1 = TankModel(with_seed(config, 211))
    a2 = TankModel(with_seed(config, 211))
    b = TankModel(with_seed(config, 212))
    traj_a1 = [a1.step().level_m for _ in range(30)]
    traj_a2 = [a2.step().level_m for _ in range(30)]
    traj_b = [b.step().level_m for _ in range(30)]
    assert traj_a1 == traj_a2
    assert traj_a1 != traj_b
