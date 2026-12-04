from __future__ import annotations

import csv
from pathlib import Path

import pytest

import metrics as mt

T0 = 1_796_000_000_000
MANIFEST_HEADER = (
    "run_id,batch,seed_set,scenario_file,scenario_id,level,seed,delay_ms,jitter_ms,loss_pct,duration_s,"
    "start_ms,end_ms,status,exit_code,note"
)


def at(t_s: float) -> dict[str, str]:
    return {"ts": str(T0 + int(t_s * 1000)), "t_s": str(t_s)}


def truth(t_s: float, level: float, seq: int, faults: int = 0, overflow=False, dry_run=False) -> dict:
    return {
        **at(t_s),
        "telemetry_seq": str(seq),
        "level_m": str(level),
        "active_faults_count": str(faults),
        "overflow": str(overflow),
        "dry_run": str(dry_run),
    }


def twin(t_s: float, estimate: float, seq: int, lag: int = 1) -> dict:
    return {**at(t_s), "telemetry_seq": str(seq), "level_est_m": str(estimate), "sync_lag_ms": str(lag)}


def event(t_s: float, kind: str, fault_type: str = "LEAK", fault_id: str = "f1") -> dict:
    return {**at(t_s), "event": kind, "type": fault_type, "fault_id": fault_id}


def alert(t_s: float, alert_type: str, state: str = "RAISED") -> dict:
    return {**at(t_s), "type": alert_type, "state": state}


def pump(t_s: float, command: str) -> dict:
    return {**at(t_s), "command": command}


def write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = list(rows[0]) if rows else ["ts", "t_s"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


RUN = mt.RunInfo("eval-S1-211", "S1", "normal", "211", "evaluation", 100.0)


def test_percentile_is_nearest_rank():
    assert mt.percentile([5, 1, 3, 2, 4], 0.95) == 5
    assert mt.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.5) == 5
    assert mt.percentile([], 0.95) is None


def test_in_window_uses_scenario_time():
    rows = [at(-1), at(5), at(50), at(100), at(101), {"ts": "1", "t_s": ""}]
    assert [r["t_s"] for r in mt.in_window(rows, 5, 100)] == ["5", "50", "100"]


def test_state_errors_pair_by_telemetry_seq_and_split_fault_free():
    gt = [truth(1, 1.00, 1), truth(2, 0.90, 2, faults=1), truth(3, 0.80, 3)]
    tw = [twin(1, 0.99, 1), twin(2, 0.95, 2)]
    errors, fault_free = mt.state_errors(gt, tw)
    assert errors == pytest.approx([0.01, 0.05])
    assert fault_free == pytest.approx([0.01])


def test_message_loss_counts_raw_seq_missing_in_delivered():
    raw = [{"seq": str(i)} for i in range(10)]
    delivered = [{"seq": str(i)} for i in range(10) if i not in (3, 7)]
    assert mt.message_loss_pct(raw, delivered) == pytest.approx(20.0)
    assert mt.message_loss_pct([], delivered) is None


def test_limit_violations_count_events_and_duration():
    gt = [truth(t, 1.0, t, overflow=t in (2, 3, 6)) for t in range(1, 9)]
    assert mt.limit_violations(gt, "overflow") == (2, pytest.approx(3.0))
    assert mt.limit_violations(gt, "dry_run") == (0, 0.0)


def test_injected_faults_pair_start_and_stop():
    faults = mt.injected_faults(
        [event(60, "STOPPED"), event(30, "STARTED"), event(80, "STARTED", "PUMP_FAILURE", "f2")]
    )
    assert [(f.fault_id, f.stop_ms is None) for f in faults] == [("f1", False), ("f2", True)]


def test_pump_failure_reference_is_first_on_inside_fault_window():
    fault = mt.Fault("f2", "PUMP_FAILURE", T0 + 30_000, T0 + 90_000)
    commands = [pump(10, "ON"), pump(40, "OFF"), pump(55, "ON"), pump(70, "ON")]
    assert mt.reference_ms(fault, commands) == ("first_pump_on", T0 + 55_000)
    assert mt.reference_ms(fault, [pump(10, "ON")]) == ("fault_start_no_pump_on", T0 + 30_000)
    leak = mt.Fault("f1", "LEAK", T0 + 30_000, None)
    assert mt.reference_ms(leak, commands) == ("fault_start", T0 + 30_000)


def test_detection_matches_first_alert_of_same_type_in_window():
    faults = [mt.Fault("f1", "LEAK", T0 + 30_000, T0 + 60_000)]
    raised = [alert(20, "LEAK"), alert(35, "STUCK_SENSOR"), alert(47, "LEAK"), alert(55, "LEAK")]
    [found] = mt.detections(RUN, faults, raised, [], T0)
    assert found.detected
    assert found.detection_time_s == pytest.approx(17.0)
    assert (found.reference_t_s, found.alert_t_s) == (30.0, 47.0)


def test_alert_after_stopped_is_not_a_detection_but_not_a_false_alarm_within_grace():
    faults = [mt.Fault("f1", "LEAK", T0 + 30_000, T0 + 60_000)]
    late = [alert(65, "LEAK")]
    [found] = mt.detections(RUN, faults, late, [], T0)
    assert not found.detected
    assert found.detection_time_s is None
    assert mt.count_alerts(late, faults, []).false_alarms == 0
    too_late = [alert(60 + mt.DETECTION_GRACE_S + 1, "LEAK")]
    assert mt.count_alerts(too_late, faults, []).false_alarms == 1


def test_pump_failure_reports_time_from_first_on_and_from_fault_start():
    faults = [mt.Fault("f2", "PUMP_FAILURE", T0 + 30_000, T0 + 120_000)]
    [found] = mt.detections(RUN, faults, [alert(80, "PUMP_FAILURE")], [pump(50, "ON")], T0)
    assert (found.reference, found.fault_start_t_s, found.reference_t_s) == ("first_pump_on", 30.0, 50.0)
    assert found.detection_time_s == pytest.approx(30.0)
    assert found.detection_from_fault_start_s == pytest.approx(50.0)


def test_pump_failure_without_on_command_is_measured_from_fault_start():
    faults = [mt.Fault("f2", "PUMP_FAILURE", T0 + 30_000, T0 + 120_000)]
    [found] = mt.detections(RUN, faults, [alert(70, "PUMP_FAILURE")], [pump(10, "ON")], T0)
    assert found.reference == "fault_start_no_pump_on"
    assert found.detected
    assert found.detection_time_s == pytest.approx(40.0)


def test_alert_classes_follow_d021():
    faults = [mt.Fault("f1", "LEAK", T0 + 30_000, T0 + 60_000)]
    gt = [truth(50, 1.85, 50, overflow=True)]
    raised = [
        alert(40, "LEAK"),
        alert(10, "LEAK"),
        alert(40, "STUCK_SENSOR"),
        alert(55, "OVERFLOW"),
        alert(80, "OVERFLOW"),
        alert(90, "TELEMETRY_TIMEOUT"),
    ]
    counts = mt.count_alerts(raised, faults, gt)
    assert counts.all_raised == 6
    assert (counts.fault_raised, counts.false_alarms) == (3, 2)
    assert (counts.limit, counts.limit_unconfirmed) == (2, 1)
    assert counts.telemetry_timeout == 1


def make_batch(tmp_path: Path) -> Path:
    folder = tmp_path / "evaluation_normal"
    rows = [
        f"{RUN.run_id},evaluation_normal,evaluation,s1_leak.yaml,S1,normal,211,0,0,0.0,100.0,1,2,ok,0,",
        "eval-S1-212,evaluation_normal,evaluation,s1_leak.yaml,S1,normal,212,0,0,0.0,100.0,1,2,failed,1,x",
    ]
    (folder).mkdir()
    (folder / "manifest.csv").write_text("\n".join([MANIFEST_HEADER, *rows]) + "\n", encoding="utf-8")
    export = folder / "export" / RUN.run_id
    gt = [truth(t, 1.0 - 0.001 * t, t, faults=int(30 <= t < 60)) for t in range(0, 101)]
    write(export / "tank_groundtruth.csv", gt)
    write(export / "twin_state.csv", [twin(t, 1.0 - 0.001 * t + 0.002, t, lag=t % 3) for t in range(0, 101)])
    write(export / "tank_telemetry_raw.csv", [{**at(t), "seq": str(t)} for t in range(0, 101)])
    write(export / "tank_telemetry.csv", [{**at(t), "seq": str(t)} for t in range(0, 101) if t != 50])
    write(export / "faults_events.csv", [event(30, "STARTED"), event(60, "STOPPED")])
    write(
        export / "alerts.csv",
        [alert(2, "TELEMETRY_TIMEOUT"), alert(45, "LEAK"), alert(70, "LEAK", "CLEARED"), alert(90, "STUCK_SENSOR")],
    )
    write(export / "pump_command.csv", [pump(10, "ON")])
    return folder


def test_batch_end_to_end(tmp_path):
    folder = make_batch(tmp_path)
    runs, found, summary = mt.compute_batch(folder)
    [run] = runs
    assert run.run_id == RUN.run_id
    assert run.window_s == pytest.approx(100.0)
    assert run.samples == 96
    assert run.state_error_mae_m == pytest.approx(0.002)
    assert run.message_loss_pct == pytest.approx(100 / 101)
    assert (run.faults, run.faults_detected) == (1, 1)
    assert (run.alerts_raised_all, run.fault_alerts_raised, run.false_alarms) == (3, 2, 1)
    assert run.telemetry_timeout_alerts == 1
    assert run.precision == pytest.approx(0.5)
    assert run.false_alarms_per_h == pytest.approx(1 / (100 / 3600))
    assert found[0].detection_time_s == pytest.approx(15.0)
    assert summary[0]["faults_detected"] == 1
    out = mt.write_batch(folder, runs, found, summary)
    assert {p.name for p in out.iterdir()} == {"metrics_runs.csv", "metrics_detections.csv", "metrics_summary.csv"}
    header = (out / "metrics_runs.csv").read_text(encoding="utf-8").splitlines()[0]
    assert header.startswith("run_id,scenario_id,level,seed,seed_set,")


def test_batch_skips_runs_without_export(tmp_path, capsys):
    folder = make_batch(tmp_path)
    for path in sorted((folder / "export" / RUN.run_id).iterdir()):
        path.unlink()
    (folder / "export" / RUN.run_id).rmdir()
    runs, _, _ = mt.compute_batch(folder)
    assert runs == []
    assert "WARNING" in capsys.readouterr().out


def test_manifest_rejects_unsafe_run_id(tmp_path):
    path = tmp_path / "manifest.csv"
    path.write_text(MANIFEST_HEADER + "\n../x,b,evaluation,s.yaml,S1,normal,1,0,0,0,10,1,2,ok,0,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="run_id"):
        mt.read_manifest(path)
