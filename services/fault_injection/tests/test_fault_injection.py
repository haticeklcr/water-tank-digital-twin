import copy
import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import yaml

from fault_injection.__main__ import main, validate
from fault_injection.runner import ScenarioRunner
from fault_injection.scenario import (
    check_seed_reuse,
    default_scenarios_dir,
    load_scenario,
    parse_scenario,
    resolve_scenario_file,
    scenario_dir_candidates,
)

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
    runner = ScenarioRunner(
        scenario, publisher, clock=clock, wall_clock_ms=lambda: int(clock.now * 1000), wait=clock.wait
    )
    return runner, publisher, clock


def first_sample(name):
    with (SAMPLES / name).open(encoding="utf-8") as handle:
        return json.loads(handle.readline())


BASE_FILES = ["s0_baseline.yaml", "s1_leak.yaml", "s2_stuck_sensor.yaml", "s3_pump_failure.yaml"]
NETWORK_LEVELS = {"n1": (200, 50, 5.0), "n2": (500, 150, 10.0)}


@pytest.mark.parametrize("name", BASE_FILES + [f"{level}_{name}" for level in NETWORK_LEVELS for name in BASE_FILES])
def test_repository_scenarios_are_valid(name):
    scenario = load_scenario(SCENARIOS / name)
    assert len(scenario.calibration_seeds) == 3
    assert len(scenario.evaluation_seeds) == 5


def test_base_scenarios_have_distinct_seeds_and_normal_network():
    seeds = []
    for name in BASE_FILES:
        scenario = load_scenario(SCENARIOS / name)
        assert scenario.scenario_id.startswith("S")
        assert (scenario.network.delay_ms, scenario.network.jitter_ms, scenario.network.loss_pct) == (0, 0, 0.0)
        seeds += list(scenario.calibration_seeds + scenario.evaluation_seeds)
    assert len(seeds) == len(set(seeds))


@pytest.mark.parametrize("level", NETWORK_LEVELS)
@pytest.mark.parametrize("name", BASE_FILES)
def test_network_variants_match_their_base_scenario(level, name):
    base = load_scenario(SCENARIOS / name)
    variant = load_scenario(SCENARIOS / f"{level}_{name}")
    assert variant.scenario_id == f"{level.upper()}-{base.scenario_id}"
    network = (variant.network.delay_ms, variant.network.jitter_ms, variant.network.loss_pct)
    assert network == NETWORK_LEVELS[level]
    assert variant.duration_s == base.duration_s
    assert variant.calibration_seeds == base.calibration_seeds
    assert variant.evaluation_seeds == base.evaluation_seeds
    strip = [(e.at_s, e.type, e.action, e.params) for e in base.events]
    assert [(e.at_s, e.type, e.action, e.params) for e in variant.events] == strip
    assert all(e.fault_id.startswith(f"{level}-") for e in variant.events)


def test_validate_command_on_folder(capsys):
    assert validate(str(SCENARIOS)) == 0
    output = capsys.readouterr().out
    assert "12/12 scenario files valid" in output
    assert "Seed rules: OK" in output


def test_validate_without_target_uses_default_folder(capsys):
    assert default_scenarios_dir().resolve() == SCENARIOS.resolve()
    assert validate(None) == 0
    assert "12/12 scenario files valid" in capsys.readouterr().out


def test_validate_single_file(capsys):
    assert validate("s1_leak.yaml") == 0
    output = capsys.readouterr().out
    assert "1/1 scenario files valid" in output
    assert "Seed rules" not in output


def _scenario(data, **changes):
    data = copy.deepcopy(data)
    data.update(changes)
    return parse_scenario(data)


def test_seed_reuse_requires_same_role(leak_data):
    first = _scenario(leak_data)
    swapped = _scenario(leak_data, seeds={"calibration": [211, 112, 113], "evaluation": [111, 212, 213, 214, 215]})
    errors = check_seed_reuse({"a.yaml": first, "b.yaml": swapped})
    assert any("seed 211 is a calibration seed in b.yaml but a evaluation seed in a.yaml" in e for e in errors)


def test_seed_reuse_requires_same_fault_events(leak_data):
    first = _scenario(leak_data)
    later = copy.deepcopy(leak_data)
    later["events"][0]["at_s"] = 310
    errors = check_seed_reuse({"a.yaml": first, "b.yaml": parse_scenario(later)})
    assert len(errors) == 8
    assert "different fault events" in errors[0]


def test_seed_reuse_allows_network_variant_with_same_events(leak_data):
    variant = copy.deepcopy(leak_data)
    variant["network"] = {"delay_ms": 200, "jitter_ms": 50, "loss_pct": 5.0}
    for event in variant["events"]:
        event["fault_id"] = "n1-" + event["fault_id"]
    assert check_seed_reuse({"a.yaml": _scenario(leak_data), "b.yaml": parse_scenario(variant)}) == []


def test_scenario_path_must_be_inside_scenarios_folder(tmp_path):
    assert resolve_scenario_file("s1_leak.yaml", SCENARIOS) == (SCENARIOS / "s1_leak.yaml").resolve()
    assert resolve_scenario_file(str(SCENARIOS / "s1_leak.yaml"), SCENARIOS).name == "s1_leak.yaml"
    outside = tmp_path / "s1_leak.yaml"
    outside.write_text((SCENARIOS / "s1_leak.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    targets = (str(outside), str(SCENARIOS / ".." / "s1_leak.yaml"), "missing.yaml", "../../config/tank_params.yaml")
    for target in targets:
        with pytest.raises(ValueError):
            resolve_scenario_file(target, SCENARIOS)


def test_main_rejects_scenario_outside_folder(tmp_path, capsys):
    outside = tmp_path / "s1_leak.yaml"
    outside.write_text((SCENARIOS / "s1_leak.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    assert main(["--scenario", str(outside)]) == 2
    assert validate(str(tmp_path)) == 1
    assert "must be located in" in capsys.readouterr().out


def test_scenarios_dir_in_image_layout(tmp_path, monkeypatch):
    monkeypatch.delenv("SCENARIOS_DIR", raising=False)
    image_root = Path(tmp_path.anchor) / "app"
    assert scenario_dir_candidates(image_root)[0] == image_root / "experiments" / "scenarios"
    assert scenario_dir_candidates(Path(tmp_path.anchor))[1] == Path(tmp_path.anchor) / "experiments" / "scenarios"
    app = tmp_path / "app"
    (app / "experiments" / "scenarios").mkdir(parents=True)
    assert default_scenarios_dir(app) == app / "experiments" / "scenarios"


def test_scenarios_dir_can_be_overridden(tmp_path, monkeypatch):
    monkeypatch.setenv("SCENARIOS_DIR", str(tmp_path))
    assert default_scenarios_dir() == tmp_path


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


class FakeInfo:
    def __init__(self, published=True, error=None):
        self.published = published
        self.error = error
        self.waited = None

    def wait_for_publish(self, timeout=None):
        self.waited = timeout
        if self.error:
            raise self.error

    def is_published(self):
        return self.published


class InfoPublisher:
    def __init__(self, infos):
        self.infos = list(infos)

    def publish(self, topic, payload, qos=0, retain=False):
        return self.infos.pop(0)


def test_wait_for_delivery_waits_for_every_message():
    infos = [FakeInfo(), FakeInfo(), FakeInfo()]
    clock = FakeClock()
    scenario = load_scenario(SCENARIOS / "s1_leak.yaml")
    runner = ScenarioRunner(scenario, InfoPublisher(infos), clock=clock, wait=clock.wait)
    runner.run(wait_for_end=False)
    assert runner.wait_for_delivery(5.0) is True
    assert all(info.waited is not None for info in infos)


@pytest.mark.parametrize("info", [FakeInfo(published=False), FakeInfo(error=RuntimeError("not connected"))])
def test_wait_for_delivery_reports_unconfirmed_message(info):
    clock = FakeClock()
    scenario = load_scenario(SCENARIOS / "s0_baseline.yaml")
    runner = ScenarioRunner(scenario, InfoPublisher([info]), clock=clock, wait=clock.wait)
    runner.run(wait_for_end=False)
    assert runner.wait_for_delivery(1.0) is False
