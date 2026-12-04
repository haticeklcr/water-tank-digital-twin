import csv
import importlib
import random
import sys
from pathlib import Path

import pytest

DEV_DIR = Path(__file__).resolve().parents[1] / "dev"
T0 = 1_000_000


@pytest.fixture(scope="module")
def calibrate():
    """The development tool, imported from services/twin/dev."""
    if str(DEV_DIR) not in sys.path:
        sys.path.insert(0, str(DEV_DIR))
    return importlib.import_module("calibrate")


def write_rows(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def manifest_row(run_id, seed_set="calibration", status="ok", scenario_id="S2", seed=111):
    return {
        "run_id": run_id,
        "batch": "calibration_normal",
        "seed_set": seed_set,
        "scenario_id": scenario_id,
        "seed": seed,
        "status": status,
    }


def stuck_sensor_export(batch_dir: Path) -> None:
    """60 s of telemetry draining at 4 mm/s, reading frozen from 20 s to 40 s."""
    rng = random.Random(1)
    rows = []
    frozen = None
    for k in range(60):
        level = round(1.0 - 0.004 * k + rng.gauss(0.0, 0.005), 4)
        if 20 <= k < 40:
            frozen = frozen if frozen is not None else rows[-1]["level_m"]
            level = frozen
        rows.append(
            {
                "ts": T0 + 1000 * k,
                "t_s": "",
                "source": "network_impairment",
                "seq": k,
                "tank_id": "tank-1",
                "level_m": level,
                "outflow_m3s": 0.006,
                "pump_state": "OFF",
                "received_ts": T0 + 1000 * k + 200,
            }
        )
    run_dir = batch_dir / "export" / "run-1"
    write_rows(run_dir / "tank_telemetry.csv", rows)
    events = [
        {"ts": T0 + 20_000, "fault_id": "f1", "type": "STUCK_SENSOR", "event": "STARTED"},
        {"ts": T0 + 40_000, "fault_id": "f1", "type": "STUCK_SENSOR", "event": "STOPPED"},
    ]
    write_rows(run_dir / "faults_events.csv", events)
    write_rows(
        batch_dir / "manifest.csv", [manifest_row("run-1"), manifest_row("bad", status="failed")]
    )


def test_manifest_keeps_valid_runs(calibrate, tmp_path):
    stuck_sensor_export(tmp_path)
    runs = calibrate.read_manifest(tmp_path)
    assert [run.run_id for run in runs] == ["run-1"]
    assert runs[0].seed == 111


def test_evaluation_batch_is_refused(calibrate, tmp_path):
    write_rows(tmp_path / "manifest.csv", [manifest_row("run-1", seed_set="evaluation", seed=211)])
    with pytest.raises(SystemExit, match="D-016"):
        calibrate.read_manifest(tmp_path)


def test_fault_windows_pair_started_and_stopped(calibrate, tmp_path):
    stuck_sensor_export(tmp_path)
    windows = calibrate.fault_windows(tmp_path / "export" / "run-1")
    assert windows == [("STUCK_SENSOR", T0 + 20_000, T0 + 40_000)]


def test_replay_detects_the_stuck_sensor(calibrate, tmp_path):
    stuck_sensor_export(tmp_path)
    _, tw, dt, _, _ = calibrate.cle.import_services()
    params = dt.load_detection_params(calibrate.cle.CONFIG)
    run = calibrate.read_manifest(tmp_path)[0]
    result = calibrate.replay_run(
        run, tmp_path / "export", tw.load_tank_params(calibrate.cle.CONFIG), params
    )
    assert result.missed == []
    assert result.unexpected == []
    assert 0 < result.detection_s["STUCK_SENSOR"] <= 5
    assert result.recorded_raised is None
