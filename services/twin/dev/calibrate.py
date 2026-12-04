"""Offline replay of exported experiment runs through the twin (Step 3.5, D-016, D-027).

Reads the per-run CSV files written by ``analysis/export_runs.py`` (Role C) for a
batch in ``experiments/results/<batch>/``, replays the received telemetry and the
pump commands through ``TwinService`` with the fault detector in arrival order,
and reports detection times, missed faults and unexpected alerts per scenario.
Threshold values can be overridden (``--set``) or swept (``--sweep``) to tune the
``twin`` section of ``config/tank_params.yaml`` on the calibration batch only.

Evaluation batches are refused: the thresholds must be frozen before any
evaluation run is looked at (D-016).

Examples (from the repository root):
    .venv\\Scripts\\python.exe services\\twin\\dev\\calibrate.py calibration_normal
    .venv\\Scripts\\python.exe services\\twin\\dev\\calibrate.py calibration_normal --sweep leak_residual_threshold_m=0.01,0.015,0.02
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import statistics
from dataclasses import dataclass, field
from pathlib import Path

import closed_loop_eval as cle

RESULTS_DIR = cle.REPO_ROOT / "experiments" / "results"
FAULT_TYPES = ("LEAK", "STUCK_SENSOR", "PUMP_FAILURE")
REFUSED_SEED_SET = "evaluation"


@dataclass(frozen=True)
class RunInfo:
    run_id: str
    scenario_id: str
    seed_set: str
    seed: int


@dataclass
class RunResult:
    run: RunInfo
    detection_s: dict[str, float] = field(default_factory=dict)
    missed: list[str] = field(default_factory=list)
    unexpected: list[tuple[float, str]] = field(default_factory=list)
    limit_alerts: list[tuple[float, str]] = field(default_factory=list)
    recorded_raised: int | None = None
    replayed_raised: int = 0


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_manifest(batch_dir: Path) -> list[RunInfo]:
    """Runs with status ok; an evaluation batch is refused (D-016)."""
    runs = []
    for row in read_rows(batch_dir / "manifest.csv"):
        if row.get("status") != "ok":
            continue
        if row["seed_set"] == REFUSED_SEED_SET:
            raise SystemExit("evaluation runs must not be used for tuning (D-016)")
        runs.append(RunInfo(row["run_id"], row["scenario_id"], row["seed_set"], int(row["seed"])))
    if not runs:
        raise SystemExit(f"no runs with status ok in {batch_dir / 'manifest.csv'}")
    return runs


def arrival_ms(row: dict[str, str]) -> int:
    """Arrival time at the broker side (influx_writer), or the payload ts."""
    return int(float(row.get("received_ts") or row["ts"]))


def load_messages(run_dir: Path) -> list[tuple[int, int, str, dict[str, str]]]:
    """Telemetry and pump commands in arrival order (telemetry first at equal times)."""
    messages = [
        (arrival_ms(r), 0, "telemetry", r) for r in read_rows(run_dir / "tank_telemetry.csv")
    ]
    messages += [(arrival_ms(r), 1, "pump", r) for r in read_rows(run_dir / "pump_command.csv")]
    messages.sort(key=lambda item: (item[0], item[1], int(float(item[3]["ts"]))))
    return messages


def fault_windows(run_dir: Path) -> list[tuple[str, int, int]]:
    """(type, started_ms, stopped_ms) from faults/events, the authoritative fault times."""
    started: dict[str, tuple[str, int]] = {}
    windows = []
    for row in read_rows(run_dir / "faults_events.csv"):
        ts = int(float(row["ts"]))
        if row["event"] == "STARTED":
            started[row["fault_id"]] = (row["type"], ts)
        elif row["event"] == "STOPPED" and row["fault_id"] in started:
            kind, start = started.pop(row["fault_id"])
            windows.append((kind, start, ts))
    return windows


def to_telemetry(tw, row: dict[str, str]):
    return tw.Telemetry(
        seq=int(float(row["seq"])),
        ts=int(float(row["ts"])),
        tank_id=row.get("tank_id") or "tank-1",
        level_m=float(row["level_m"]),
        outflow_m3s=float(row["outflow_m3s"]),
        pump_state=row["pump_state"],
    )


def replay(messages, tw, twin) -> tuple[list[tuple[int, str, str]], list[int]]:
    """Run the messages through the twin; return the alerts and the pump ON times."""
    alerts: list[tuple[int, str, str]] = []
    on_times: list[int] = []
    for arrival, _, kind, row in messages:
        twin.check_timeout(arrival)
        if kind == "telemetry":
            twin.handle_telemetry(to_telemetry(tw, row), arrival)
        else:
            command = tw.PumpCommand(ts=int(float(row["ts"])), command=row["command"])
            twin.handle_pump_command(command)
            if command.command == "ON":
                on_times.append(command.ts)
        alerts += [(arrival, a["type"], a["state"]) for a in twin.take_alerts()]
    return alerts, on_times


def evaluate(run: RunInfo, alerts, on_times, windows, t0_ms: int) -> RunResult:
    """Detection report in seconds from the start of the run, as in closed_loop_eval."""
    stats = cle.LoopStats()
    stats.alerts = [((t - t0_ms) / 1000.0, kind, state) for t, kind, state in alerts]
    settings_windows = []
    for kind, start, stop in windows:
        window = cle.FaultWindow(kind, (start - t0_ms) / 1000.0, (stop - t0_ms) / 1000.0)
        settings_windows.append(window)
        first_on = next((t for t in on_times if start <= t < stop), None)
        if first_on is not None:
            stats.first_on_in_fault_s[kind] = (first_on - t0_ms) / 1000.0
    report = cle.detection_report(stats, cle.RunSettings(faults=tuple(settings_windows)))
    result = RunResult(run, detection_s=report["detection_s"])
    result.missed = [w.type for w in settings_windows if w.type not in report["detection_s"]]
    result.unexpected = report["unexpected"]
    result.limit_alerts = report["limit_alerts"]
    result.replayed_raised = sum(1 for _, _, state in alerts if state == "RAISED")
    return result


def recorded_raised(run_dir: Path) -> int | None:
    rows = read_rows(run_dir / "alerts.csv")
    return sum(1 for r in rows if r.get("state") == "RAISED") if rows else None


def replay_run(run: RunInfo, export_dir: Path, tank_params, detection_params) -> RunResult:
    _, tw, dt, _, _ = cle.import_services()
    run_dir = export_dir / run.run_id
    messages = load_messages(run_dir)
    if not messages:
        raise SystemExit(f"no telemetry exported for run {run.run_id} in {run_dir}")
    twin = tw.TwinService(tank_params, dt.FaultDetector(detection_params))
    alerts, on_times = replay(messages, tw, twin)
    result = evaluate(run, alerts, on_times, fault_windows(run_dir), messages[0][0])
    result.recorded_raised = recorded_raised(run_dir)
    return result


def summary_by_scenario(results: list[RunResult]) -> dict[str, dict]:
    summary: dict[str, dict] = {}
    for result in results:
        entry = summary.setdefault(
            result.run.scenario_id,
            {"runs": 0, "missed": 0, "unexpected": 0, "limit": 0, "times": {}},
        )
        entry["runs"] += 1
        entry["missed"] += len(result.missed)
        entry["unexpected"] += len(result.unexpected)
        entry["limit"] += len(result.limit_alerts)
        for kind, value in result.detection_s.items():
            entry["times"].setdefault(kind, []).append(value)
    return summary


def format_times(times: dict[str, list[float]]) -> str:
    return "  ".join(
        f"{kind} {statistics.mean(values):.1f}/{max(values):.1f} s"
        for kind, values in times.items()
    )


def print_results(results: list[RunResult], verbose: bool) -> None:
    if verbose:
        for r in results:
            print(
                f"  {r.run.run_id}: detection={r.detection_s} missed={r.missed} "
                f"unexpected={r.unexpected} limit={r.limit_alerts} "
                f"raised replay/recorded={r.replayed_raised}/{r.recorded_raised}"
            )
    for scenario_id, entry in sorted(summary_by_scenario(results).items()):
        print(
            f"  {scenario_id:<7} runs={entry['runs']} missed={entry['missed']} "
            f"unexpected={entry['unexpected']} limit_alerts={entry['limit']}  "
            f"{format_times(entry['times'])}"
        )


def parse_overrides(pairs: list[str], params) -> dict[str, float]:
    names = {f.name for f in dataclasses.fields(params)}
    overrides = {}
    for pair in pairs:
        name, _, value = pair.partition("=")
        if name not in names:
            raise SystemExit(f"unknown setting {name}; choose from {sorted(names)}")
        overrides[name] = float(value)
    return overrides


def run_batch(runs, export_dir, tank_params, detection_params) -> list[RunResult]:
    return [replay_run(run, export_dir, tank_params, detection_params) for run in runs]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "batch", help="batch folder in experiments/results, e.g. calibration_normal"
    )
    parser.add_argument(
        "--set", nargs="*", default=[], metavar="NAME=VALUE", help="override thresholds"
    )
    parser.add_argument(
        "--sweep", metavar="NAME=V1,V2,...", help="replay once per value of one setting"
    )
    parser.add_argument("--verbose", action="store_true", help="one line per run")
    args = parser.parse_args(argv)
    _, tw, dt, _, _ = cle.import_services()
    batch_dir = RESULTS_DIR / args.batch
    runs = read_manifest(batch_dir)
    tank_params = tw.load_tank_params(cle.CONFIG)
    base = dt.load_detection_params(cle.CONFIG)
    base = dataclasses.replace(base, **parse_overrides(args.set, base))
    export_dir = batch_dir / "export"
    if not args.sweep:
        print(f"{len(runs)} runs of batch {args.batch} with {base}")
        print_results(run_batch(runs, export_dir, tank_params, base), args.verbose)
        return 0
    name, _, values = args.sweep.partition("=")
    parse_overrides([f"{name}=0"], base)
    for value in values.split(","):
        params = dataclasses.replace(base, **{name: float(value)})
        dt.validate(params)
        print(f"{name} = {value}")
        print_results(run_batch(runs, export_dir, tank_params, params), args.verbose)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
