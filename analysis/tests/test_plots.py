from __future__ import annotations

import pytest
from test_metrics import RUN, alert, at, event, make_batch

import metrics as mt
import plots as pl


def run_data(tmp_path, info=RUN) -> pl.RunData:
    folder = make_batch(tmp_path)
    return pl.RunData(info, folder / "export" / RUN.run_id)


def test_base_scenario_drops_network_prefix():
    assert [pl.base_scenario(s) for s in ("S0", "N1-S0", "N2-S3")] == ["S0", "S0", "S3"]


def test_detection_times_keep_detected_faults_by_type_and_level():
    rows = [
        {"fault_type": "LEAK", "level": "N1", "detected": "True", "detection_time_s": "38.5"},
        {"fault_type": "LEAK", "level": "N1", "detected": "False", "detection_time_s": ""},
        {"fault_type": "STUCK_SENSOR", "level": "normal", "detected": "True", "detection_time_s": "3.0"},
    ]
    times = pl.detection_times(rows)
    assert times["LEAK"]["N1"] == [38.5]
    assert times["STUCK_SENSOR"]["normal"] == [3.0]


def test_configured_loss_per_level_from_ok_runs():
    manifest = [
        {"status": "ok", "level": "normal", "loss_pct": "0.0"},
        {"status": "ok", "level": "N2", "loss_pct": "10.0"},
        {"status": "failed", "level": "N1", "loss_pct": "5.0"},
    ]
    assert pl.configured_loss(manifest) == {"normal": 0.0, "N2": 10.0}


def test_message_losses_group_runs_by_level():
    rows = [{"level": "N1", "message_loss_pct": "4.5"}, {"level": "N1", "message_loss_pct": ""}]
    assert pl.message_losses(rows) == {"N1": [4.5]}


def test_ecdf_is_sorted_and_ends_at_one():
    xs, ys = pl.ecdf([3.0, 1.0, 2.0, 2.0])
    assert xs == [1.0, 2.0, 2.0, 3.0]
    assert ys == pytest.approx([0.25, 0.5, 0.75, 1.0])


def test_fault_windows_close_open_faults_at_run_end():
    events = [event(30, "STARTED"), event(60, "STOPPED"), event(80, "STARTED", "PUMP_FAILURE", "f2")]
    assert pl.fault_windows(events, 100.0) == [("LEAK", 30.0, 60.0), ("PUMP_FAILURE", 80.0, 100.0)]


def test_raised_alerts_ignore_cleared():
    alerts = [alert(10, "LEAK"), alert(20, "LEAK", "CLEARED")]
    assert pl.raised_alerts(alerts) == [("LEAK", 10.0)]


def test_pump_steps_map_state_to_zero_and_one():
    rows = [{**at(1), "pump_state": "OFF"}, {**at(2), "pump_state": "ON"}, {"t_s": "", "pump_state": "ON"}]
    assert pl.pump_steps(rows) == ([1.0, 2.0], [0.0, 1.0])


def test_state_errors_mm_skip_warm_up_and_group_by_base_scenario(tmp_path):
    info = mt.RunInfo(RUN.run_id, "N1-S1", "N1", "211", "evaluation", 100.0)
    errors = pl.state_errors_mm([run_data(tmp_path, info)])
    assert list(errors) == [("S1", "N1")]
    assert len(errors[("S1", "N1")]) == 96
    assert errors[("S1", "N1")][0] == pytest.approx(2.0)


def test_select_examples_validates_run_ids(tmp_path):
    runs = [run_data(tmp_path)]
    assert pl.select_examples(runs, None) == runs
    assert pl.select_examples(runs, [RUN.run_id]) == runs
    with pytest.raises(ValueError, match="run ID"):
        pl.select_examples(runs, ["../x"])


def test_draw_batch_writes_all_figures(tmp_path):
    folder = make_batch(tmp_path)
    runs, found, summary = mt.compute_batch(folder)
    mt.write_batch(folder, runs, found, summary)
    written = pl.draw_batch(folder)
    assert {p.name for p in written} == {
        "detection_time.png",
        "sync_lag_cdf.png",
        "message_loss.png",
        "state_error.png",
        f"example_{RUN.run_id}.png",
    }
    assert all(p.stat().st_size > 0 for p in written)


def test_draw_batch_without_metrics_skips_metric_figures(tmp_path):
    folder = make_batch(tmp_path)
    names = {p.name for p in pl.draw_batch(folder)}
    assert "detection_time.png" not in names
    assert "state_error.png" in names
