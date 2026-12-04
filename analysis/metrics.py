"""Compute the evaluation metrics of every run of a batch from the per-run CSV export.

Reads experiments/results/<batch>/manifest.csv (runs with status "ok") and the files
written by export_runs.py, and writes to experiments/results/<batch>/metrics/:

    metrics_runs.csv        one row per run
    metrics_detections.csv  one row per injected fault
    metrics_summary.csv     one row per scenario and network level

Metric definitions: PROJECT_PROMPT Section 5.5, D-021 (targets, pump-failure reference)
and D-024 (run windows, scenario time t_s).

Examples:
    python analysis/metrics.py pilot
    python analysis/metrics.py evaluation_normal
"""

from __future__ import annotations

import argparse
import csv
import math
import statistics
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from export_runs import EXPORT_DIR_NAME, MANIFEST_NAME, RUN_ID_PATTERN, STATUS_OK, batch_dir

METRICS_DIR_NAME = "metrics"
WARMUP_S = 5.0
DETECTION_GRACE_S = 30.0
LIMIT_MATCH_S = 10.0
PUMP_FAILURE = "PUMP_FAILURE"
FAULT_ALERTS = frozenset({"LEAK", "STUCK_SENSOR", PUMP_FAILURE})
LIMIT_ALERTS = {"OVERFLOW": "overflow", "DRY_RUN": "dry_run"}
TELEMETRY_TIMEOUT = "TELEMETRY_TIMEOUT"

Row = dict[str, str]


@dataclass(frozen=True)
class RunInfo:
    run_id: str
    scenario_id: str
    level: str
    seed: str
    seed_set: str
    duration_s: float


@dataclass(frozen=True)
class Fault:
    fault_id: str
    fault_type: str
    start_ms: int
    stop_ms: int | None


@dataclass
class Detection:
    run_id: str
    scenario_id: str
    level: str
    seed: str
    fault_id: str
    fault_type: str
    reference: str
    fault_start_t_s: float | None
    reference_t_s: float | None
    alert_t_s: float | None
    detected: bool
    detection_time_s: float | None
    detection_from_fault_start_s: float | None


@dataclass
class RunMetrics:
    run_id: str
    scenario_id: str
    level: str
    seed: str
    seed_set: str
    window_s: float
    samples: int
    state_error_mae_m: float | None
    state_error_rmse_m: float | None
    state_error_max_m: float | None
    state_error_mae_fault_free_m: float | None
    state_error_max_fault_free_m: float | None
    sync_lag_mean_ms: float | None
    sync_lag_p95_ms: float | None
    message_loss_pct: float | None
    overflow_events: int
    overflow_s: float
    dry_run_events: int
    dry_run_s: float
    faults: int
    faults_detected: int
    alerts_raised_all: int
    fault_alerts_raised: int
    false_alarms: int
    false_alarms_per_h: float
    precision: float | None
    limit_alerts: int
    limit_alerts_unconfirmed: int
    telemetry_timeout_alerts: int


# ----- input -----------------------------------------------------------------


def read_csv(path: Path) -> list[Row]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def number(value: str | None) -> float | None:
    if value is None or value == "":
        return None
    return float(value)


def flag(value: str | None) -> bool:
    return str(value).strip().lower() == "true"


def read_manifest(path: Path) -> list[RunInfo]:
    runs = []
    for row in read_csv(path):
        if row.get("status") != STATUS_OK:
            continue
        if not RUN_ID_PATTERN.fullmatch(row["run_id"]):
            raise ValueError(f"invalid run_id '{row['run_id']}' in {path}")
        runs.append(
            RunInfo(
                run_id=row["run_id"],
                scenario_id=row.get("scenario_id", ""),
                level=row.get("level", ""),
                seed=row.get("seed", ""),
                seed_set=row.get("seed_set", ""),
                duration_s=float(row["duration_s"]),
            )
        )
    return runs


def in_window(rows: Iterable[Row], start_s: float, end_s: float) -> list[Row]:
    """Rows whose scenario time t_s lies in [start_s, end_s]."""
    selected = []
    for row in rows:
        t_s = number(row.get("t_s"))
        if t_s is not None and start_s <= t_s <= end_s:
            selected.append(row)
    return selected


# ----- statistics ------------------------------------------------------------


def percentile(values: list[float], fraction: float) -> float | None:
    """Nearest-rank percentile."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return ordered[rank - 1]


def mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


# ----- single metrics --------------------------------------------------------


def state_errors(groundtruth: list[Row], twin: list[Row]) -> tuple[list[float], list[float]]:
    """|h_true - h_twin| per telemetry message, all samples and fault-free samples."""
    estimates = {row["telemetry_seq"]: number(row["level_est_m"]) for row in twin}
    errors, fault_free = [], []
    for row in groundtruth:
        estimate = estimates.get(row["telemetry_seq"])
        if estimate is None:
            continue
        error = abs(float(row["level_m"]) - estimate)
        errors.append(error)
        if row.get("active_faults_count") in ("0", "0.0", ""):
            fault_free.append(error)
    return errors, fault_free


def message_loss_pct(raw: list[Row], delivered: list[Row]) -> float | None:
    sent = {row["seq"] for row in raw}
    if not sent:
        return None
    received = {row["seq"] for row in delivered}
    return 100.0 * len(sent - received) / len(sent)


def limit_violations(groundtruth: list[Row], column: str) -> tuple[int, float]:
    """Number of violation events (False -> True) and their total duration in seconds."""
    events, duration_s, previous = 0, 0.0, False
    for index, row in enumerate(groundtruth):
        active = flag(row.get(column))
        if active and not previous:
            events += 1
        if active and index + 1 < len(groundtruth):
            duration_s += (int(groundtruth[index + 1]["ts"]) - int(row["ts"])) / 1000
        elif active:
            duration_s += 1.0
        previous = active
    return events, duration_s


# ----- faults and alerts -----------------------------------------------------


def injected_faults(events: list[Row]) -> list[Fault]:
    starts: dict[str, Row] = {}
    faults = []
    for row in sorted(events, key=lambda r: int(r["ts"])):
        if row["event"] == "STARTED":
            starts[row["fault_id"]] = row
        elif row["event"] == "STOPPED" and row["fault_id"] in starts:
            start = starts.pop(row["fault_id"])
            faults.append(Fault(row["fault_id"], start["type"], int(start["ts"]), int(row["ts"])))
    faults += [Fault(fid, row["type"], int(row["ts"]), None) for fid, row in starts.items()]
    return sorted(faults, key=lambda fault: fault.start_ms)


def reference_ms(fault: Fault, pump_commands: list[Row]) -> tuple[str, int]:
    """Start of the detection-time measurement (D-021).

    For a pump failure the reference is the first pump ON command inside the fault window;
    without such a command (the pump was already on) it falls back to the fault start.
    """
    if fault.fault_type != PUMP_FAILURE:
        return "fault_start", fault.start_ms
    for row in sorted(pump_commands, key=lambda r: int(r["ts"])):
        ts = int(row["ts"])
        inside = ts >= fault.start_ms and (fault.stop_ms is None or ts <= fault.stop_ms)
        if inside and row.get("command") == "ON":
            return "first_pump_on", ts
    return "fault_start_no_pump_on", fault.start_ms


def matching_alert(fault: Fault, start_ms: int, raised: list[Row]) -> Row | None:
    """First alert of the fault's type while the fault is active."""
    stop_ms = math.inf if fault.stop_ms is None else fault.stop_ms
    for row in raised:
        if row["type"] == fault.fault_type and start_ms <= int(row["ts"]) <= stop_ms:
            return row
    return None


def limit_alert_is_true(alert: Row, groundtruth: list[Row]) -> bool:
    column = LIMIT_ALERTS[alert["type"]]
    ts = int(alert["ts"])
    return any(flag(row.get(column)) and abs(int(row["ts"]) - ts) <= LIMIT_MATCH_S * 1000 for row in groundtruth)


def fault_window_alert(alert: Row, faults: list[Fault]) -> bool:
    """A fault alert belongs to an injected fault: same type, between STARTED and STOPPED + grace."""
    ts = int(alert["ts"])
    for fault in faults:
        stop_ms = math.inf if fault.stop_ms is None else fault.stop_ms + DETECTION_GRACE_S * 1000
        if alert["type"] == fault.fault_type and fault.start_ms <= ts <= stop_ms:
            return True
    return False


def seconds_between(start_ms: int | None, end_ms: int | None) -> float | None:
    if start_ms is None or end_ms is None:
        return None
    return round((end_ms - start_ms) / 1000, 3)


def t_s_of(ts_ms: int | None, t0_ms: int | None) -> float | None:
    if ts_ms is None or t0_ms is None:
        return None
    return round((ts_ms - t0_ms) / 1000, 3)


def detections(run: RunInfo, faults: list[Fault], raised: list[Row], pumps: list[Row], t0_ms: int | None):
    result = []
    for fault in faults:
        reference, start_ms = reference_ms(fault, pumps)
        alert = matching_alert(fault, start_ms, raised)
        alert_ms = int(alert["ts"]) if alert else None
        result.append(
            Detection(
                run_id=run.run_id,
                scenario_id=run.scenario_id,
                level=run.level,
                seed=run.seed,
                fault_id=fault.fault_id,
                fault_type=fault.fault_type,
                reference=reference,
                fault_start_t_s=t_s_of(fault.start_ms, t0_ms),
                reference_t_s=t_s_of(start_ms, t0_ms),
                alert_t_s=t_s_of(alert_ms, t0_ms),
                detected=alert is not None,
                detection_time_s=seconds_between(start_ms, alert_ms),
                detection_from_fault_start_s=seconds_between(fault.start_ms, alert_ms),
            )
        )
    return result


# ----- one run ---------------------------------------------------------------


def scenario_t0_ms(rows: Iterable[Row]) -> int | None:
    for row in rows:
        t_s = number(row.get("t_s"))
        if t_s is not None:
            return int(row["ts"]) - round(t_s * 1000)
    return None


@dataclass(frozen=True)
class AlertCounts:
    all_raised: int
    fault_raised: int
    false_alarms: int
    limit: int
    limit_unconfirmed: int
    telemetry_timeout: int


def count_alerts(raised: list[Row], faults: list[Fault], groundtruth: list[Row]) -> AlertCounts:
    """Alert classes of D-021: fault alerts (precision), limit alerts, communication alerts."""
    fault_alerts = [a for a in raised if a["type"] in FAULT_ALERTS]
    limit_alerts = [a for a in raised if a["type"] in LIMIT_ALERTS]
    return AlertCounts(
        all_raised=len(raised),
        fault_raised=len(fault_alerts),
        false_alarms=sum(not fault_window_alert(a, faults) for a in fault_alerts),
        limit=len(limit_alerts),
        limit_unconfirmed=sum(not limit_alert_is_true(a, groundtruth) for a in limit_alerts),
        telemetry_timeout=sum(a["type"] == TELEMETRY_TIMEOUT for a in raised),
    )


def run_metrics(run: RunInfo, folder: Path) -> tuple[RunMetrics, list[Detection]]:
    names = (
        "tank_groundtruth",
        "twin_state",
        "tank_telemetry_raw",
        "tank_telemetry",
        "alerts",
        "faults_events",
        "pump_command",
    )
    data = {name: read_csv(folder / f"{name}.csv") for name in names}
    window_s = run.duration_s
    truth_all = in_window(data["tank_groundtruth"], 0.0, window_s)
    twin_all = in_window(data["twin_state"], 0.0, window_s)
    errors, fault_free = state_errors(in_window(truth_all, WARMUP_S, window_s), twin_all)
    lags = [float(row["sync_lag_ms"]) for row in twin_all if row.get("sync_lag_ms")]
    raised = [row for row in in_window(data["alerts"], 0.0, window_s) if row["state"] == "RAISED"]
    faults = injected_faults(data["faults_events"])
    found = detections(run, faults, raised, data["pump_command"], scenario_t0_ms(data["tank_groundtruth"]))
    counts = count_alerts(raised, faults, data["tank_groundtruth"])
    overflow_events, overflow_s = limit_violations(truth_all, "overflow")
    dry_events, dry_s = limit_violations(truth_all, "dry_run")
    true_fault_alerts = counts.fault_raised - counts.false_alarms
    metrics = RunMetrics(
        run_id=run.run_id,
        scenario_id=run.scenario_id,
        level=run.level,
        seed=run.seed,
        seed_set=run.seed_set,
        window_s=window_s,
        samples=len(errors),
        state_error_mae_m=mean(errors),
        state_error_rmse_m=math.sqrt(mean([e * e for e in errors])) if errors else None,
        state_error_max_m=max(errors, default=None),
        state_error_mae_fault_free_m=mean(fault_free),
        state_error_max_fault_free_m=max(fault_free, default=None),
        sync_lag_mean_ms=mean(lags),
        sync_lag_p95_ms=percentile(lags, 0.95),
        message_loss_pct=message_loss_pct(in_window(data["tank_telemetry_raw"], 0.0, window_s), data["tank_telemetry"]),
        overflow_events=overflow_events,
        overflow_s=overflow_s,
        dry_run_events=dry_events,
        dry_run_s=dry_s,
        faults=len(faults),
        faults_detected=sum(d.detected for d in found),
        alerts_raised_all=counts.all_raised,
        fault_alerts_raised=counts.fault_raised,
        false_alarms=counts.false_alarms,
        false_alarms_per_h=counts.false_alarms / (window_s / 3600) if window_s > 0 else 0.0,
        precision=true_fault_alerts / counts.fault_raised if counts.fault_raised else None,
        limit_alerts=counts.limit,
        limit_alerts_unconfirmed=counts.limit_unconfirmed,
        telemetry_timeout_alerts=counts.telemetry_timeout,
    )
    return metrics, found


# ----- summary ---------------------------------------------------------------


def _values(members: list[RunMetrics], name: str) -> list[float]:
    return [getattr(run, name) for run in members if getattr(run, name) is not None]


def _total(members: list[RunMetrics], name: str) -> int:
    return sum(getattr(run, name) for run in members)


def summary_row(scenario_id: str, level: str, members: list[RunMetrics], found: list[Detection]) -> dict:
    ids = {run.run_id for run in members}
    mine = [d for d in found if d.run_id in ids]
    times = [d.detection_time_s for d in mine if d.detection_time_s is not None]
    from_start = [d.detection_from_fault_start_s for d in mine if d.detection_from_fault_start_s is not None]
    hours = sum(run.window_s for run in members) / 3600
    fault_alerts, false_alarms = _total(members, "fault_alerts_raised"), _total(members, "false_alarms")
    return {
        "scenario_id": scenario_id,
        "level": level,
        "runs": len(members),
        "state_error_mae_m": mean(_values(members, "state_error_mae_m")),
        "state_error_max_m": max(_values(members, "state_error_max_m"), default=None),
        "sync_lag_mean_ms": mean(_values(members, "sync_lag_mean_ms")),
        "sync_lag_p95_ms_max": max(_values(members, "sync_lag_p95_ms"), default=None),
        "message_loss_pct": mean(_values(members, "message_loss_pct")),
        "threshold_violation_events": _total(members, "overflow_events") + _total(members, "dry_run_events"),
        "threshold_violation_s": sum(run.overflow_s + run.dry_run_s for run in members),
        "faults": _total(members, "faults"),
        "faults_detected": _total(members, "faults_detected"),
        "detection_time_mean_s": mean(times),
        "detection_time_max_s": max(times, default=None),
        "detection_from_fault_start_mean_s": mean(from_start),
        "detection_from_fault_start_max_s": max(from_start, default=None),
        "alerts_raised_all": _total(members, "alerts_raised_all"),
        "fault_alerts_raised": fault_alerts,
        "false_alarms": false_alarms,
        "false_alarms_per_h": false_alarms / hours if hours else 0.0,
        "precision": (fault_alerts - false_alarms) / fault_alerts if fault_alerts else None,
        "limit_alerts": _total(members, "limit_alerts"),
        "limit_alerts_unconfirmed": _total(members, "limit_alerts_unconfirmed"),
        "telemetry_timeout_alerts": _total(members, "telemetry_timeout_alerts"),
    }


def summarize(runs: list[RunMetrics], found: list[Detection]) -> list[dict[str, object]]:
    groups: dict[tuple[str, str], list[RunMetrics]] = defaultdict(list)
    for run in runs:
        groups[(run.scenario_id, run.level)].append(run)
    return [summary_row(scenario, level, members, found) for (scenario, level), members in sorted(groups.items())]


# ----- output ----------------------------------------------------------------


def fmt(value: object) -> object:
    if isinstance(value, float):
        return round(value, 6)
    return "" if value is None else value


def write_rows(path: Path, columns: list[str], rows: Iterable[Mapping[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows({key: fmt(row.get(key)) for key in columns} for row in rows)


def compute_batch(folder: Path) -> tuple[list[RunMetrics], list[Detection], list[dict[str, object]]]:
    runs, found = [], []
    for info in read_manifest(folder / MANIFEST_NAME):
        export = folder / EXPORT_DIR_NAME / info.run_id
        if not export.is_dir():
            print(f"WARNING {info.run_id}: no export in {export}; run export_runs.py first")
            continue
        metrics, detected = run_metrics(info, export)
        runs.append(metrics)
        found.extend(detected)
    return runs, found, summarize(runs, found)


def write_batch(folder: Path, runs: list[RunMetrics], found: list[Detection], summary: list[dict]) -> Path:
    out = folder / METRICS_DIR_NAME
    write_rows(out / "metrics_runs.csv", [f.name for f in fields(RunMetrics)], (asdict(r) for r in runs))
    write_rows(out / "metrics_detections.csv", [f.name for f in fields(Detection)], (asdict(d) for d in found))
    if summary:
        write_rows(out / "metrics_summary.csv", list(summary[0]), summary)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compute evaluation metrics from the per-run CSV export.")
    parser.add_argument("batch", help="Batch name, i.e. a folder in experiments/results")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        folder = batch_dir(args.batch)
        runs, found, summary = compute_batch(folder)
    except (OSError, ValueError, KeyError) as exc:
        print(f"ERROR: {exc}")
        return 1
    if not runs:
        print(f"No exported runs with status {STATUS_OK} in batch {folder.name}")
        return 1
    out = write_batch(folder, runs, found, summary)
    for row in summary:
        print(
            f"{row['scenario_id']} {row['level']}: runs={row['runs']} "
            f"MAE={fmt(row['state_error_mae_m'])} m, detected {row['faults_detected']}/{row['faults']}, "
            f"false alarms={row['false_alarms']}, all alerts={row['alerts_raised_all']}"
        )
    print(f"Metrics written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
