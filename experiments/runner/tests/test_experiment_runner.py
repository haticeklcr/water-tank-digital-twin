from __future__ import annotations

import csv
from pathlib import Path

import pytest

from experiment_runner import __main__ as cli
from experiment_runner.batch import (
    BatchRunner,
    clear_network_config,
    compose_up,
    fault_injection_run,
    seed_in_env,
)
from experiment_runner.keep_awake import KeepAwake
from experiment_runner.manifest import COLUMNS, Manifest, RunRecord
from experiment_runner.plan import (
    ScenarioInfo,
    build_plan,
    default_batch_name,
    estimate_s,
    level_of,
    load_scenario_info,
    load_scenarios,
)
from experiment_runner.shell import Result

REPO_ROOT = Path(__file__).resolve().parents[3]
SCENARIOS_DIR = REPO_ROOT / "experiments" / "scenarios"


def info(scenario_id: str = "S1", file_name: str = "s1_leak.yaml", duration_s: float = 900.0) -> ScenarioInfo:
    return ScenarioInfo(
        file_name=file_name,
        scenario_id=scenario_id,
        level=level_of(scenario_id),
        duration_s=duration_s,
        calibration_seeds=(111, 112, 113),
        evaluation_seeds=(211, 212, 213, 214, 215),
        delay_ms=0,
        jitter_ms=0,
        loss_pct=0.0,
    )


class FakeShell:
    def __init__(self, seed_env: bool = True) -> None:
        self.calls: list[tuple[list[str], dict | None]] = []
        self.logged: list[list[str]] = []
        self.seed_env = seed_env
        self.fail_when: str | None = None
        self.run_result = Result(0)
        self.interrupt_run = False
        self.on_run = None
        self.last_seed: str | None = None

    def run(self, args, env=None, timeout_s=None):
        self.calls.append((list(args), dict(env) if env else None))
        if env and "RANDOM_SEED" in env:
            self.last_seed = env["RANDOM_SEED"]
        if self.fail_when and self.fail_when in " ".join(args):
            return Result(1, "error line\nlast error line")
        if args[:2] == ["docker", "inspect"]:
            values = [f"RANDOM_SEED={self.last_seed}"] if self.seed_env else ["PATH=/usr/bin"]
            return Result(0, '["MQTT_HOST=mosquitto", ' + ", ".join(f'"{v}"' for v in values) + "]\n")
        return Result(0, "")

    def run_logged(self, args, log_path, env=None, timeout_s=None):
        self.logged.append(list(args))
        if self.on_run:
            self.on_run()
        if self.interrupt_run:
            raise KeyboardInterrupt
        return self.run_result


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def wall_ms(self) -> int:
        return 1_700_000_000_000 + int(self.now * 1000)


def make_runner(tmp_path: Path, shell: FakeShell, clock: FakeClock, run_s: float = 900.0, max_failures: int = 3):
    def advance():
        clock.now += run_s

    shell.on_run = advance
    manifest = Manifest(tmp_path / "batch" / "manifest.csv")
    runner = BatchRunner(
        shell,
        manifest,
        "test",
        tmp_path / "batch" / "logs",
        out=lambda line: None,
        wall_ms=clock.wall_ms,
        monotonic=clock.monotonic,
        max_consecutive_failures=max_failures,
    )
    return runner, manifest


def read_rows(manifest: Manifest) -> list[dict]:
    with manifest.path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_level_of():
    assert level_of("S0") == "normal"
    assert level_of("N1-S2") == "N1"
    assert level_of("N2-S3") == "N2"
    with pytest.raises(ValueError):
        level_of("N3-S1")


def test_repository_scenarios_load():
    scenarios = load_scenarios(SCENARIOS_DIR)
    assert len(scenarios) == 12
    assert {s.level for s in scenarios} == {"normal", "N1", "N2"}
    leak = next(s for s in scenarios if s.scenario_id == "N1-S1")
    assert (leak.delay_ms, leak.jitter_ms, leak.loss_pct) == (200, 50, 5.0)
    assert leak.calibration_seeds == (111, 112, 113)


def test_full_evaluation_plan_matches_scenario_readme():
    runs = build_plan(load_scenarios(SCENARIOS_DIR), "evaluation", ["normal", "N1", "N2"])
    assert len(runs) == 60
    per_level = sum(r.scenario.duration_s for r in runs if r.scenario.level == "N1")
    assert per_level == pytest.approx(5 * 4600)
    assert [r.scenario.level for r in runs][:20] == ["normal"] * 20


def test_plan_order_ids_and_filters():
    scenarios = [info("N1-S1", "n1_s1_leak.yaml"), info("S1"), info("S0", "s0_baseline.yaml", 1800)]
    runs = build_plan(scenarios, "calibration", ["normal", "N1"])
    assert [r.run_id for r in runs][:4] == ["cal-S0-111", "cal-S0-112", "cal-S0-113", "cal-S1-111"]
    assert runs[-1].run_id == "cal-N1-S1-113"
    only = build_plan(scenarios, "evaluation", ["normal"], files=["s1_leak.yaml"], seeds=[213])
    assert [r.run_id for r in only] == ["eval-S1-213"]


def test_plan_rejects_bad_selection():
    scenarios = [info()]
    with pytest.raises(ValueError):
        build_plan(scenarios, "training", ["normal"])
    with pytest.raises(ValueError):
        build_plan(scenarios, "evaluation", ["N3"])
    with pytest.raises(ValueError):
        build_plan(scenarios, "evaluation", ["normal"], files=["missing.yaml"])
    with pytest.raises(ValueError):
        build_plan(scenarios, "evaluation", ["normal"], seeds=[999])


def test_estimate_and_default_batch_name():
    runs = build_plan([info()], "calibration", ["normal"])
    assert estimate_s(runs) == pytest.approx(3 * (900 + 45))
    assert default_batch_name("evaluation", ["N2", "normal", "N1"]) == "evaluation_normal-N1-N2"


def test_invalid_scenario_file(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("scenario_id: S9\nduration_s: 10\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_scenario_info(path)
    path.write_text("scenario_id: S9\nduration_s: 10\nseeds: {calibration: [1], evaluation: [x]}\n"
                    "network: {delay_ms: 0, jitter_ms: 0, loss_pct: 0}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_scenario_info(path)


def test_command_builders():
    assert compose_up(["simulator"], recreate=True) == [
        "docker", "compose", "up", "-d", "--force-recreate", "--no-deps", "--wait", "--wait-timeout", "180", "simulator"
    ]
    assert "--force-recreate" not in compose_up(["mosquitto"], recreate=False)
    assert clear_network_config()[-3:] == ["network/config", "-r", "-n"]
    assert fault_injection_run("s1_leak.yaml") == [
        "docker", "compose", "--profile", "experiment", "run", "--rm", "-T",
        "fault_injection", "--scenario", "s1_leak.yaml",
    ]


def test_seed_in_env():
    assert seed_in_env('["A=1", "RANDOM_SEED=211"]', 211)
    assert not seed_in_env('["RANDOM_SEED="]', 211)
    assert not seed_in_env('["RANDOM_SEED=2110"]', 211)
    assert not seed_in_env("not json", 211)


def test_successful_run_sequence_and_manifest(tmp_path):
    shell, clock = FakeShell(), FakeClock()
    runner, manifest = make_runner(tmp_path, shell, clock)
    run = build_plan([info()], "evaluation", ["normal"], seeds=[211])[0]
    record = runner.execute(run)
    assert record.status == "ok"
    assert record.exit_code == "0"
    assert record.end_ms - record.start_ms == 900_000
    commands = [" ".join(args) for args, _ in shell.calls]
    assert commands[0].endswith("mosquitto influxdb influx_writer")
    assert "mosquitto_pub -t network/config -r -n" in commands[1]
    assert commands[2].endswith("network_impairment twin control")
    assert commands[3].endswith("simulator")
    seeded = [env for _, env in shell.calls if env]
    assert seeded == [{"RANDOM_SEED": "211"}, {"RANDOM_SEED": "211"}]
    assert shell.logged == [fault_injection_run("s1_leak.yaml")]
    rows = read_rows(manifest)
    assert list(rows[0].keys()) == COLUMNS
    assert rows[0]["run_id"] == "eval-S1-211"
    assert rows[0]["status"] == "ok"


def test_missing_seed_in_container_fails_run(tmp_path):
    shell, clock = FakeShell(seed_env=False), FakeClock()
    runner, manifest = make_runner(tmp_path, shell, clock)
    record = runner.execute(build_plan([info()], "evaluation", ["normal"], seeds=[211])[0])
    assert record.status == "failed"
    assert "RANDOM_SEED=211 not set in wt-simulator" in record.note
    assert shell.logged == []


def test_failed_step_is_recorded(tmp_path):
    shell, clock = FakeShell(), FakeClock()
    shell.fail_when = "mosquitto_pub"
    runner, manifest = make_runner(tmp_path, shell, clock)
    record = runner.execute(build_plan([info()], "evaluation", ["normal"], seeds=[211])[0])
    assert record.status == "failed"
    assert record.note == "clear network/config failed (exit 1): last error line"


@pytest.mark.parametrize(
    ("result", "run_s", "status"),
    [(Result(None), 1080.0, "timeout"), (Result(3), 5.0, "failed"), (Result(0), 120.0, "incomplete")],
)
def test_run_outcomes(tmp_path, result, run_s, status):
    shell, clock = FakeShell(), FakeClock()
    shell.run_result = result
    runner, manifest = make_runner(tmp_path, shell, clock, run_s=run_s)
    record = runner.execute(build_plan([info()], "evaluation", ["normal"], seeds=[211])[0])
    assert record.status == status


def test_resume_skips_completed_runs(tmp_path):
    shell, clock = FakeShell(), FakeClock()
    runner, manifest = make_runner(tmp_path, shell, clock)
    runs = build_plan([info()], "calibration", ["normal"])
    runner.execute(runs[0])
    summary = runner.run_all(runs)
    assert (summary.ok, summary.skipped, summary.failed) == (2, 1, [])
    assert len(shell.logged) == 3
    assert [r["status"] for r in read_rows(manifest)] == ["ok", "ok", "ok"]


def test_failed_run_is_retried_on_resume(tmp_path):
    shell, clock = FakeShell(), FakeClock()
    shell.run_result = Result(1)
    runner, manifest = make_runner(tmp_path, shell, clock)
    runs = build_plan([info()], "evaluation", ["normal"], seeds=[211])
    assert runner.run_all(runs).failed == ["eval-S1-211"]
    shell.run_result = Result(0)
    assert runner.run_all(runs).ok == 1
    assert [r["status"] for r in read_rows(manifest)] == ["failed", "ok"]


def test_batch_stops_after_consecutive_failures(tmp_path):
    shell, clock = FakeShell(), FakeClock()
    shell.run_result = Result(1)
    runner, manifest = make_runner(tmp_path, shell, clock, max_failures=2)
    summary = runner.run_all(build_plan([info()], "evaluation", ["normal"]))
    assert summary.aborted
    assert summary.failed == ["eval-S1-211", "eval-S1-212"]


def test_interrupt_is_recorded(tmp_path):
    shell, clock = FakeShell(), FakeClock()
    shell.interrupt_run = True
    runner, manifest = make_runner(tmp_path, shell, clock)
    summary = runner.run_all(build_plan([info()], "evaluation", ["normal"]))
    assert summary.interrupted
    assert [r["status"] for r in read_rows(manifest)] == ["interrupted"]


def test_preflight_reports_first_failure(tmp_path):
    shell, clock = FakeShell(), FakeClock()
    runner, _ = make_runner(tmp_path, shell, clock)
    assert runner.preflight(build=True) is None
    commands = [" ".join(args) for args, _ in shell.calls]
    assert "docker compose --profile experiment build fault_injection" in commands
    assert "docker compose --profile experiment run --rm -T fault_injection --validate" in commands
    shell.calls.clear()
    assert runner.preflight(build=False) is None
    assert not any(" build" in " ".join(args) for args, _ in shell.calls)
    shell.fail_when = "--validate"
    assert runner.preflight(build=False).startswith("validate scenarios failed")


def test_restore_clears_network_and_recreates_relay(tmp_path):
    shell, clock = FakeShell(), FakeClock()
    runner, _ = make_runner(tmp_path, shell, clock)
    runner.restore()
    commands = [" ".join(args) for args, _ in shell.calls]
    assert "mosquitto_pub" in commands[0]
    assert commands[1].endswith("network_impairment")


def test_manifest_rejects_foreign_columns(tmp_path):
    path = tmp_path / "manifest.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    manifest = Manifest(path)
    with pytest.raises(ValueError):
        manifest.completed_run_ids()


def test_manifest_appends_header_once(tmp_path):
    manifest = Manifest(tmp_path / "m" / "manifest.csv")
    record = RunRecord("r", "b", "evaluation", "f.yaml", "S1", "normal", 1, 0, 0, 0.0, 900.0, status="ok")
    manifest.append(record)
    manifest.append(record)
    lines = manifest.path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == ",".join(COLUMNS)
    assert len(lines) == 3


def test_keep_awake_is_inactive_off_windows():
    with KeepAwake(platform="linux") as keep_awake:
        assert not keep_awake.active


def test_cli_dry_run_prints_plan(capsys):
    assert cli.main(["--set", "evaluation", "--level", "N1", "--dry-run", "--batch", "pytest-dry-run"]) == 0
    output = capsys.readouterr().out
    assert "Batch pytest-dry-run: 20 run(s), 0 already ok, 20 to run" in output
    assert "Estimated time: 6.6 h" in output
    assert "eval-N1-S3-235" in output


def test_cli_rejects_unknown_scenario(capsys):
    assert cli.main(["--set", "evaluation", "--level", "normal", "--scenario", "x.yaml", "--dry-run"]) == 2
    assert "Invalid selection" in capsys.readouterr().out


def test_cli_rejects_wrong_repo(tmp_path, capsys):
    assert cli.main(["--set", "evaluation", "--level", "normal", "--repo", str(tmp_path), "--dry-run"]) == 2


def test_cli_execute_exit_codes(tmp_path, capsys):
    runs = build_plan([info()], "evaluation", ["normal"], seeds=[211])
    shell, clock = FakeShell(), FakeClock()
    runner, _ = make_runner(tmp_path / "ok", shell, clock)
    assert cli.execute(runner, runs, build=False) == 0
    shell, clock = FakeShell(), FakeClock()
    shell.run_result = Result(1)
    runner, _ = make_runner(tmp_path / "failed", shell, clock)
    assert cli.execute(runner, runs, build=False) == 1
    shell, clock = FakeShell(), FakeClock()
    shell.fail_when = "docker info"
    runner, _ = make_runner(tmp_path / "preflight", shell, clock)
    assert cli.execute(runner, runs, build=False) == 2
    assert "Preflight failed: docker info failed" in capsys.readouterr().out
