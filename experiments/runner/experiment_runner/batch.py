"""Executes planned runs one after another on the Docker Compose stack and records them in the manifest."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from experiment_runner.manifest import (
    STATUS_FAILED,
    STATUS_INCOMPLETE,
    STATUS_INTERRUPTED,
    STATUS_OK,
    STATUS_TIMEOUT,
    Manifest,
    RunRecord,
)
from experiment_runner.plan import PlannedRun
from experiment_runner.shell import Shell

COMPOSE = ["docker", "compose"]
EXPERIMENT = ["--profile", "experiment"]
INFRA_SERVICES = ["mosquitto", "influxdb", "influx_writer"]
RUN_SERVICES = ["network_impairment", "twin", "control"]
SIMULATOR = "simulator"
BROKER_CONTAINER = "wt-mosquitto"
SEEDED_CONTAINERS = {"simulator": "wt-simulator", "network_impairment": "wt-network-impairment"}
UP_TIMEOUT_S = 180
STEP_TIMEOUT_S = 900.0
RUN_GRACE_S = 180.0
DURATION_TOLERANCE_S = 1.0
MAX_CONSECUTIVE_FAILURES = 3


def compose_up(services: list[str], recreate: bool) -> list[str]:
    args = [*COMPOSE, "up", "-d"]
    if recreate:
        args += ["--force-recreate", "--no-deps"]
    return args + ["--wait", "--wait-timeout", str(UP_TIMEOUT_S), *services]


def clear_network_config() -> list[str]:
    return ["docker", "exec", BROKER_CONTAINER, "mosquitto_pub", "-t", "network/config", "-r", "-n"]


def inspect_env(container: str) -> list[str]:
    return ["docker", "inspect", "--format", "{{json .Config.Env}}", container]


def fault_injection(*args: str) -> list[str]:
    return [*COMPOSE, *EXPERIMENT, "run", "--rm", "-T", "fault_injection", *args]


def fault_injection_run(scenario_file: str) -> list[str]:
    return fault_injection("--scenario", scenario_file)


def seed_in_env(output: str, seed: int) -> bool:
    try:
        env = json.loads(output.strip())
    except json.JSONDecodeError:
        return False
    return isinstance(env, list) and f"RANDOM_SEED={seed}" in env


class StepError(RuntimeError):
    pass


@dataclass
class Summary:
    ok: int = 0
    skipped: int = 0
    failed: list[str] = field(default_factory=list)
    aborted: bool = False
    interrupted: bool = False


class BatchRunner:
    def __init__(
        self,
        shell: Shell,
        manifest: Manifest,
        batch: str,
        logs_dir: Path,
        out: Callable[[str], None] = print,
        wall_ms: Callable[[], int] = lambda: int(time.time() * 1000),
        monotonic: Callable[[], float] = time.monotonic,
        max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
    ) -> None:
        self._shell = shell
        self._manifest = manifest
        self._batch = batch
        self._logs_dir = logs_dir
        self._out = out
        self._wall_ms = wall_ms
        self._monotonic = monotonic
        self._max_failures = max_consecutive_failures

    def _step(self, name: str, args: list[str], env: dict[str, str] | None = None) -> str:
        result = self._shell.run(args, env=env, timeout_s=STEP_TIMEOUT_S)
        if not result.ok:
            detail = "timed out" if result.timed_out else f"exit {result.returncode}"
            tail = result.output.strip().splitlines()[-1:] if result.output.strip() else []
            raise StepError(f"{name} failed ({detail}){': ' + tail[0] if tail else ''}")
        return result.output

    def preflight(self, build: bool) -> str | None:
        steps: list[tuple[str, list[str]]] = [("docker info", ["docker", "info", "--format", "{{.ServerVersion}}"])]
        if build:
            steps.append(("build services", [*COMPOSE, "build"]))
            steps.append(("build fault_injection", [*COMPOSE, *EXPERIMENT, "build", "fault_injection"]))
        steps.append(("validate scenarios", fault_injection("--validate")))
        steps.append(("start infrastructure", compose_up(INFRA_SERVICES, recreate=False)))
        for name, args in steps:
            self._out(f"Preflight: {name}")
            try:
                self._step(name, args)
            except StepError as exc:
                return str(exc)
        return None

    def _prepare(self, run: PlannedRun) -> None:
        env = {"RANDOM_SEED": str(run.seed)}
        self._step("start infrastructure", compose_up(INFRA_SERVICES, recreate=False))
        self._step("clear network/config", clear_network_config())
        self._step("recreate relay, twin and control", compose_up(RUN_SERVICES, recreate=True), env)
        self._step("recreate simulator", compose_up([SIMULATOR], recreate=True), env)
        for service, container in SEEDED_CONTAINERS.items():
            output = self._step(f"inspect {service}", inspect_env(container))
            if not seed_in_env(output, run.seed):
                raise StepError(
                    f"RANDOM_SEED={run.seed} not set in {container}; is RANDOM_SEED passed in docker-compose.yml?"
                )

    def _record(self, run: PlannedRun) -> RunRecord:
        s = run.scenario
        return RunRecord(
            run_id=run.run_id,
            batch=self._batch,
            seed_set=run.seed_set,
            scenario_file=s.file_name,
            scenario_id=s.scenario_id,
            level=s.level,
            seed=run.seed,
            delay_ms=s.delay_ms,
            jitter_ms=s.jitter_ms,
            loss_pct=s.loss_pct,
            duration_s=s.duration_s,
        )

    def execute(self, run: PlannedRun) -> RunRecord:
        record = self._record(run)
        try:
            self._prepare(run)
            record.start_ms = self._wall_ms()
            started = self._monotonic()
            result = self._shell.run_logged(
                fault_injection_run(run.scenario.file_name),
                self._logs_dir / f"{run.run_id}.log",
                timeout_s=run.scenario.duration_s + RUN_GRACE_S,
            )
            elapsed = self._monotonic() - started
            record.end_ms = self._wall_ms()
            record.exit_code = "" if result.timed_out else str(result.returncode)
            if result.timed_out:
                record.status = STATUS_TIMEOUT
            elif not result.ok:
                record.status = STATUS_FAILED
                record.note = "fault_injection failed"
            elif elapsed + DURATION_TOLERANCE_S < run.scenario.duration_s:
                record.status = STATUS_INCOMPLETE
                record.note = f"ran {elapsed:.0f} s of {run.scenario.duration_s:.0f} s"
            else:
                record.status = STATUS_OK
        except StepError as exc:
            record.status = STATUS_FAILED
            record.note = str(exc)
        except KeyboardInterrupt:
            record.status = STATUS_INTERRUPTED
            record.end_ms = self._wall_ms()
            self._manifest.append(record)
            raise
        self._manifest.append(record)
        return record

    def run_all(self, runs: list[PlannedRun]) -> Summary:
        summary = Summary()
        done = self._manifest.completed_run_ids()
        consecutive = 0
        total = len(runs)
        try:
            for index, run in enumerate(runs, start=1):
                if run.run_id in done:
                    summary.skipped += 1
                    self._out(f"[{index}/{total}] {run.run_id}: already ok, skipped")
                    continue
                self._out(f"[{index}/{total}] {run.run_id}: {run.scenario.file_name}, seed {run.seed}, "
                          f"{run.scenario.duration_s:.0f} s")
                record = self.execute(run)
                note = f" ({record.note})" if record.note else ""
                self._out(f"[{index}/{total}] {run.run_id}: {record.status}{note}")
                if record.status == STATUS_OK:
                    summary.ok += 1
                    consecutive = 0
                    continue
                summary.failed.append(run.run_id)
                consecutive += 1
                if consecutive >= self._max_failures:
                    summary.aborted = True
                    self._out(f"Stopped after {consecutive} failed runs in a row")
                    break
        except KeyboardInterrupt:
            summary.interrupted = True
            self._out("Interrupted; the current run is recorded as interrupted")
        return summary

    def restore(self) -> None:
        for name, args in (
            ("clear network/config", clear_network_config()),
            ("recreate relay", compose_up(["network_impairment"], recreate=True)),
        ):
            result = self._shell.run(args, timeout_s=STEP_TIMEOUT_S)
            if not result.ok:
                self._out(f"Warning: {name} failed after the batch; see services/network_impairment/README.md")
                return
        self._out("Network settings restored to config/tank_params.yaml")
