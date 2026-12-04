"""Export the InfluxDB data of each experiment run to one CSV file per topic.

Reads the manifest of a batch written by the experiment runner (D-024), selects the
runs with status "ok" and writes, for every run and measurement, the points inside the
run window [start_ms, end_ms] to experiments/results/<batch>/export/<run_id>/<measurement>.csv.

Examples:
    python analysis/export_runs.py pilot
    python analysis/export_runs.py calibration_normal --measurements twin_state tank_telemetry pump_command
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = REPO_ROOT / ".env"
RESULTS_DIR = REPO_ROOT / "experiments" / "results"
MANIFEST_NAME = "manifest.csv"
EXPORT_DIR_NAME = "export"
RUN_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")

MEASUREMENTS = (
    "tank_telemetry_raw",
    "tank_telemetry",
    "tank_groundtruth",
    "pump_command",
    "twin_state",
    "alerts",
    "faults_control",
    "faults_events",
    "network_config",
)

REQUIRED_COLUMNS = ("run_id", "start_ms", "end_ms", "status")
STATUS_OK = "ok"
NS_PER_MS = 1_000_000
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
INTERNAL_COLUMNS = frozenset({"result", "table", "_start", "_stop", "_time", "_measurement"})
LEADING_COLUMNS = ("ts", "t_s", "source", "seq")
SCENARIO_START_SOURCE = "fault_injection"

Querier = Callable[[str], Iterable[Any]]


@dataclass(frozen=True)
class Run:
    run_id: str
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class InfluxSettings:
    url: str
    token: str
    org: str
    bucket: str


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def influx_settings(env: Mapping[str, str], env_file: Mapping[str, str]) -> InfluxSettings:
    def value(name: str, default: str = "") -> str:
        return env.get(name) or env_file.get(name) or default

    port = value("INFLUX_PORT", "8086")
    settings = InfluxSettings(
        url=value("INFLUX_URL", f"http://localhost:{port}"),
        token=value("INFLUX_TOKEN"),
        org=value("INFLUX_ORG"),
        bucket=value("INFLUX_BUCKET"),
    )
    missing = [
        name
        for name, text in (
            ("INFLUX_TOKEN", settings.token),
            ("INFLUX_ORG", settings.org),
            ("INFLUX_BUCKET", settings.bucket),
        )
        if not text
    ]
    if missing:
        raise ValueError(f"Missing {', '.join(missing)} (set them in .env or the environment)")
    return settings


def batch_dir(name: str, results_dir: Path = RESULTS_DIR) -> Path:
    """Return the folder of an existing batch in experiments/results."""
    batches = sorted(entry for entry in results_dir.iterdir() if entry.is_dir()) if results_dir.is_dir() else []
    for entry in batches:
        if entry.name == name:
            return entry
    known = ", ".join(entry.name for entry in batches) or "none"
    raise ValueError(f"No batch '{name}' in {results_dir} (found: {known})")


def _parse_run(row: Mapping[str, str], line_no: int) -> Run:
    if not RUN_ID_PATTERN.fullmatch(row["run_id"]):
        raise ValueError(f"manifest line {line_no}: invalid run_id '{row['run_id']}'")
    try:
        start_ms, end_ms = int(row["start_ms"]), int(row["end_ms"])
    except ValueError as exc:
        raise ValueError(f"manifest line {line_no}: start_ms and end_ms must be integers") from exc
    if end_ms <= start_ms:
        raise ValueError(f"manifest line {line_no}: end_ms must be after start_ms")
    return Run(row["run_id"], start_ms, end_ms)


def read_runs(path: Path, run_ids: Iterable[str] = ()) -> list[Run]:
    """Return the runs with status ok, optionally restricted to the given run IDs."""
    wanted = set(run_ids)
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = [name for name in REQUIRED_COLUMNS if name not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path} is missing the columns: {', '.join(missing)}")
        runs = [
            _parse_run(row, line_no)
            for line_no, row in enumerate(reader, start=2)
            if row["status"] == STATUS_OK and (not wanted or row["run_id"] in wanted)
        ]
    unknown = wanted - {run.run_id for run in runs}
    if unknown:
        raise ValueError(f"No run with status ok for: {', '.join(sorted(unknown))}")
    return runs


def flux_query(bucket: str, measurement: str, run: Run) -> str:
    start_ns = run.start_ms * NS_PER_MS
    stop_ns = (run.end_ms + 1) * NS_PER_MS
    return (
        f'from(bucket: "{bucket}")\n'
        f"  |> range(start: time(v: {start_ns}), stop: time(v: {stop_ns}))\n"
        f'  |> filter(fn: (r) => r._measurement == "{measurement}")\n'
        '  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")\n'
        "  |> group()\n"
        '  |> sort(columns: ["_time"])\n'
    )


def to_epoch_ms(moment: datetime) -> int:
    return (moment - EPOCH) // (datetime.resolution * 1000)


def records_to_rows(tables: Iterable[Any]) -> list[dict[str, Any]]:
    rows = []
    for table in tables:
        for record in table.records:
            row = {key: value for key, value in record.values.items() if key not in INTERNAL_COLUMNS}
            row["ts"] = to_epoch_ms(record.get_time())
            rows.append(row)
    rows.sort(key=lambda row: (row["ts"], row.get("seq", 0)))
    return rows


def scenario_start_ms(network_config_rows: Iterable[Mapping[str, Any]]) -> int | None:
    """Scenario time t = 0: the first network/config message published by fault_injection."""
    starts = [row["ts"] for row in network_config_rows if row.get("source") == SCENARIO_START_SOURCE]
    return min(starts) if starts else None


def add_scenario_time(rows: list[dict[str, Any]], t0_ms: int | None) -> None:
    for row in rows:
        row["t_s"] = "" if t0_ms is None else round((row["ts"] - t0_ms) / 1000, 3)


def column_order(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    keys: set[str] = set()
    for row in rows:
        keys.update(row)
    keys.update(("ts", "t_s"))
    leading = [name for name in LEADING_COLUMNS if name in keys]
    return leading + sorted(keys - set(leading))


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=column_order(rows), restval="", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def export_run(run: Run, measurements: Iterable[str], query: Querier, bucket: str, out_dir: Path) -> dict[str, int]:
    """Export one run; returns the number of rows per measurement."""
    fetched = {name: records_to_rows(query(flux_query(bucket, name, run))) for name in MEASUREMENTS}
    t0_ms = scenario_start_ms(fetched["network_config"])
    if t0_ms is None:
        print(f"WARNING {run.run_id}: no network/config from {SCENARIO_START_SOURCE}; t_s left empty")
    counts = {}
    for name in measurements:
        rows = fetched[name]
        add_scenario_time(rows, t0_ms)
        write_csv(out_dir / run.run_id / f"{name}.csv", rows)
        counts[name] = len(rows)
    return counts


def write_summary(path: Path, summary: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["run_id", "measurement", "rows"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(summary)


def export_runs(
    runs: Iterable[Run], measurements: list[str], query: Querier, bucket: str, out_dir: Path
) -> list[dict[str, Any]]:
    summary = []
    for run in runs:
        counts = export_run(run, measurements, query, bucket, out_dir)
        print(f"{run.run_id}: " + ", ".join(f"{name}={count}" for name, count in counts.items()))
        summary += [{"run_id": run.run_id, "measurement": name, "rows": count} for name, count in counts.items()]
    write_summary(out_dir / "export_summary.csv", summary)
    return summary


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export InfluxDB data per experiment run to CSV files.")
    parser.add_argument("batch", help="Batch name, i.e. a folder in experiments/results with a manifest.csv")
    parser.add_argument(
        "--measurements",
        nargs="+",
        choices=MEASUREMENTS,
        default=list(MEASUREMENTS),
        help="Measurements to export (default: all)",
    )
    parser.add_argument("--run-id", nargs="+", default=[], help="Only these runs")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        settings = influx_settings(os.environ, read_env_file(ENV_FILE))
        folder = batch_dir(args.batch)
        runs = read_runs(folder / MANIFEST_NAME, args.run_id)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 1
    if not runs:
        print(f"No runs with status {STATUS_OK} in batch {folder.name}")
        return 1
    out_dir = folder / EXPORT_DIR_NAME

    from influxdb_client import InfluxDBClient
    from influxdb_client.rest import ApiException
    from urllib3.exceptions import HTTPError

    try:
        with InfluxDBClient(url=settings.url, token=settings.token, org=settings.org, timeout=120_000) as client:
            export_runs(runs, args.measurements, client.query_api().query, settings.bucket, out_dir)
    except (ApiException, HTTPError, OSError) as exc:
        print(f"ERROR: InfluxDB query failed at {settings.url}: {exc}")
        return 1
    print(f"Exported {len(runs)} run(s) to {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
