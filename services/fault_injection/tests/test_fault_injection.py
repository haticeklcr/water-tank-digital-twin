import copy
import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import yaml

from fault_injection.__main__ import validate
from fault_injection.runner import ScenarioRunner
from fault_injection.scenario import load_scenario, parse_scenario

REPO_ROOT = Path(__file__).resolve().parents[3]
SCENARIOS = REPO_ROOT / "experiments" / "scenarios"
SAMPLES = REPO_ROOT / "samples"


@dataclass
class FakePublisher:
    clock: "FakeClock"
    messages: list = field(default_factory=list)

    def publish(self, topic, payload, qos=0, retain=False):
        self.messages.append({"t": self.clock.now, "topic": topic, "payload": json.loads(payload),
                              "qos": qos, "retain": retain})


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def wait(self, seconds):
        self.now += seconds


@pytest.fixture
def leak_data():
    with (SCENARIOS / "s1_leak.yaml").open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def make_runner(scenario):
    clock = FakeClock()
    publisher = FakePublisher(clock)
    runner = ScenarioRunner(scenario, publisher, clock=clock, wall_clock_ms=lambda: int(clock.now * 1000), wait=clock.wait)
    return runner, publisher, clock


def first_sample(name):
    with (SAMPLES / name).open(encoding="utf-8") as handle:
        return json.loads(handle.readline())


@pytest.mark.parametrize("name", ["s0_baseline.yaml", "s1_leak.yaml", "s2_stuck_sensor.yaml", "s3_pump_failure.yaml"])
def test_repository_scenarios_are_valid(name):
    scenario = load_scenario(SCENARIOS / name)
    assert scenario.scenario_id.startswith("S")
    assert len(scenario.calibration_seeds) == 3
    assert len(scenario.evaluation_seeds) == 5


def test_seeds_are_unique_across_all_scenarios():
    seeds = []
    for path in SCENARIOS.glob("*.yaml"):
        scenario = load_scenario(path)
        seeds += list(scenario.calibration_seeds + scenario.evaluation_seeds)
    assert len(seeds) == len(set(seeds))


def test_validate_command_on_folder(capsys):
    assert validate(str(SCENARIOS)) == 0
    assert "4/4 scenario files valid" in capsys.readouterr().out


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda d: d["events"][0].update(at_s=900), "at_s"),
        (lambda d: d["events"][0].update(type="FIRE"), "type"),
        (lambda d: d["events"][0].update(action="PAUSE"), "action"),
        (lambda d: d["events"].pop(0), "no matching START"),
        (lambda d: d["events"].insert(1, dict(d["events"][0], at_s=400, fault_id="x")), "while"),
        (lambda d: d["seeds"].update(evaluation=[111]), "unique"),
        (lambda d: d["network"].update(loss_pct=150), "loss_pct"),
        (lambda d: d.update(duration_s=0), "duration_s"),
        (lambda d: d["events"][0]["params"].update(max_rate_m3s="big"), "must be a number"),
    ],
)
def test_invalid_scenarios_are_rejected(leak_data, mutate, message):
    data = copy.deepcopy(leak_data)
    mutate(data)
    with pytest.raises(ValueError, match=message):
        parse_scenario(data)


def test_start_without_stop_is_allowed(leak_data):
    data = copy.deepcopy(leak_data)
    data["events"].pop()
    assert len(parse_scenario(data).events) == 1


def test_events_are_sorted_by_time(leak_data):
    data = copy.deepcopy(leak_data)
    data["events"].reverse()
    scenario = parse_scenario(data)
    assert [e.action for e in scenario.events] == ["START", "STOP"]


def test_runner_publishes_network_then_faults_at_scheduled_times():
    runner, publisher, clock = make_runner(load_scenario(SCENARIOS / "s1_leak.yaml"))
    assert runner.run() == 2
    topics_times = [(m["topic"], m["t"]) for m in publisher.messages]
    assert topics_times == [("network/config", 0.0), ("faults/control", 300.0), ("faults/control", 600.0)]
    assert clock.now == pytest.approx(900.0)


def test_runner_payloads_match_contract_samples():
    runner, publisher, _ = make_runner(load_scenario(SCENARIOS / "s1_leak.yaml"))
    runner.run()
    network, start, stop = (m["payload"] for m in publisher.messages)
    assert list(network) == list(first_sample("network_config.jsonl"))
    assert list(start) == list(first_sample("faults_control.jsonl"))
    assert start["action"] == "START"
    assert start["params"] == {"max_rate_m3s": 0.002, "ramp_s": 30.0}
    assert (start["seq"], stop["seq"]) == (0, 1)
    assert start["source"] == "fault_injection"


def test_runner_qos_and_retain_follow_contract():
    runner, publisher, _ = make_runner(load_scenario(SCENARIOS / "s1_leak.yaml"))
    runner.run()
    network = publisher.messages[0]
    assert (network["qos"], network["retain"]) == (1, True)
    for message in publisher.messages[1:]:
        assert message["qos"] == 1
        assert message["retain"] is False


def test_baseline_publishes_only_network_config():
    runner, publisher, clock = make_runner(load_scenario(SCENARIOS / "s0_baseline.yaml"))
    assert runner.run() == 0
    assert [m["topic"] for m in publisher.messages] == ["network/config"]
    assert clock.now == pytest.approx(1800.0)


def test_no_wait_end_returns_after_last_event():
    runner, _, clock = make_runner(load_scenario(SCENARIOS / "s3_pump_failure.yaml"))
    runner.run(wait_for_end=False)
    assert clock.now == pytest.approx(700.0)


def test_stop_interrupts_the_scenario():
    scenario = load_scenario(SCENARIOS / "s1_leak.yaml")
    clock = FakeClock()
    publisher = FakePublisher(clock)

    def wait_then_stop(seconds):
        clock.wait(seconds)
        runner.stop()

    runner = ScenarioRunner(scenario, publisher, clock=clock, wait=wait_then_stop)
    assert runner.run() == 0
    assert [m["topic"] for m in publisher.messages] == ["network/config"]
