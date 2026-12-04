from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import export_runs as ex

MANIFEST_HEADER = (
    "run_id,batch,seed_set,scenario_file,scenario_id,level,seed,delay_ms,jitter_ms,loss_pct,duration_s,"
    "start_ms,end_ms,status,exit_code,note"
)
T0 = 1764838800000


def manifest(tmp_path: Path, rows: list[str]) -> Path:
    path = tmp_path / "manifest.csv"
    path.write_text("\n".join([MANIFEST_HEADER, *rows]) + "\n", encoding="utf-8")
    return path


def row(run_id: str, start: int, end: int, status: str = "ok") -> str:
    return f"{run_id},pilot,calibration,s1_leak.yaml,S1,normal,111,0,0,0.0,900,{start},{end},{status},0,"


class FakeRecord:
    def __init__(self, ts_ms: int, values: dict) -> None:
        self.values = {"result": "_result", "table": 0, "_start": None, "_stop": None, "_measurement": "m", **values}
        self._time = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)

    def get_time(self) -> datetime:
        return self._time


class FakeTable:
    def __init__(self, records: list[FakeRecord]) -> None:
        self.records = records


def fake_query(data: dict[str, list[FakeRecord]]):
    queries: list[str] = []

    def query(flux: str):
        queries.append(flux)
        name = flux.split('r._measurement == "')[1].split('"')[0]
        return [FakeTable(data.get(name, []))]

    query.queries = queries
    return query


def test_read_runs_keeps_only_ok_rows(tmp_path):
    path = manifest(tmp_path, [row("cal-S1-111", 1, 2, "failed"), row("cal-S1-111", 10, 20), row("cal-S2-112", 30, 40)])
    runs = ex.read_runs(path)
    assert [(r.run_id, r.start_ms, r.end_ms) for r in runs] == [("cal-S1-111", 10, 20), ("cal-S2-112", 30, 40)]


def test_read_runs_filters_by_run_id(tmp_path):
    path = manifest(tmp_path, [row("a", 1, 2), row("b", 3, 4)])
    assert [r.run_id for r in ex.read_runs(path, ["b"])] == ["b"]


def test_read_runs_rejects_unknown_run_id(tmp_path):
    path = manifest(tmp_path, [row("a", 1, 2), row("b", 3, 4, "failed")])
    with pytest.raises(ValueError, match="b"):
        ex.read_runs(path, ["b"])


def test_read_runs_requires_columns(tmp_path):
    path = tmp_path / "manifest.csv"
    path.write_text("run_id,status\na,ok\n", encoding="utf-8")
    with pytest.raises(ValueError, match="start_ms"):
        ex.read_runs(path)


def test_read_runs_rejects_empty_window(tmp_path):
    path = manifest(tmp_path, [row("a", 5, 5)])
    with pytest.raises(ValueError, match="end_ms"):
        ex.read_runs(path)


def test_flux_query_covers_the_whole_window():
    flux = ex.flux_query("water_tank", "twin_state", ex.Run("a", 1000, 2000))
    assert 'from(bucket: "water_tank")' in flux
    assert "start: time(v: 1000000000)" in flux
    assert "stop: time(v: 2001000000)" in flux
    assert 'r._measurement == "twin_state"' in flux
    assert "pivot(" in flux


def test_records_to_rows_drops_internal_columns_and_sorts():
    tables = [
        FakeTable(
            [FakeRecord(T0 + 2000, {"seq": 2, "level_m": 1.0}), FakeRecord(T0 + 1000, {"seq": 1, "level_m": 0.9})]
        )
    ]
    rows = ex.records_to_rows(tables)
    assert [r["seq"] for r in rows] == [1, 2]
    assert rows[0] == {"seq": 1, "level_m": 0.9, "ts": T0 + 1000}


def test_to_epoch_ms_is_exact():
    moment = datetime(2026, 12, 4, 12, 0, 0, 123000, tzinfo=timezone.utc)
    assert ex.to_epoch_ms(moment) == int(moment.timestamp()) * 1000 + 123
    assert ex.to_epoch_ms(moment + timedelta(microseconds=999)) == ex.to_epoch_ms(moment)


def test_scenario_start_uses_first_fault_injection_message():
    rows = [
        {"ts": 5, "source": "fault_injection"},
        {"ts": 1, "source": "manual"},
        {"ts": 9, "source": "fault_injection"},
    ]
    assert ex.scenario_start_ms(rows) == 5
    assert ex.scenario_start_ms([{"ts": 1, "source": "manual"}]) is None


def test_export_writes_one_csv_per_measurement_with_scenario_time(tmp_path):
    data = {
        "network_config": [FakeRecord(T0, {"source": "fault_injection", "seq": 0, "delay_ms": 0})],
        "twin_state": [FakeRecord(T0 + 1500, {"source": "twin", "seq": 7, "residual_m": 0.002, "health": "OK"})],
    }
    query = fake_query(data)
    summary = ex.export_runs(
        [ex.Run("cal-S1-111", T0 - 5000, T0 + 900000)], ["twin_state", "pump_command"], query, "water_tank", tmp_path
    )
    assert {(s["measurement"], s["rows"]) for s in summary} == {("twin_state", 1), ("pump_command", 0)}
    with (tmp_path / "cal-S1-111" / "twin_state.csv").open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["ts"] == str(T0 + 1500)
    assert rows[0]["t_s"] == "1.5"
    assert rows[0]["health"] == "OK"
    header = (tmp_path / "cal-S1-111" / "twin_state.csv").read_text(encoding="utf-8").splitlines()[0]
    assert header.startswith("ts,t_s,source,seq,")
    assert (tmp_path / "cal-S1-111" / "pump_command.csv").read_text(encoding="utf-8").strip() == "ts,t_s"
    assert (tmp_path / "export_summary.csv").exists()
    assert len(query.queries) == len(ex.MEASUREMENTS)


def test_export_without_scenario_start_leaves_t_s_empty(tmp_path, capsys):
    data = {"tank_telemetry": [FakeRecord(T0, {"source": "simulator", "seq": 0, "level_m": 1.0})]}
    ex.export_runs([ex.Run("a", T0 - 1, T0 + 1)], ["tank_telemetry"], fake_query(data), "b", tmp_path)
    with (tmp_path / "a" / "tank_telemetry.csv").open(newline="", encoding="utf-8") as handle:
        assert next(csv.DictReader(handle))["t_s"] == ""
    assert "WARNING" in capsys.readouterr().out


def test_influx_settings_from_env_file_and_overrides():
    file_values = {"INFLUX_PORT": "18086", "INFLUX_TOKEN": "t", "INFLUX_ORG": "n22", "INFLUX_BUCKET": "water_tank"}
    settings = ex.influx_settings({}, file_values)
    assert settings.url == "http://localhost:18086"
    assert ex.influx_settings({"INFLUX_URL": "http://h:1"}, file_values).url == "http://h:1"
    with pytest.raises(ValueError, match="INFLUX_TOKEN"):
        ex.influx_settings({}, {"INFLUX_ORG": "o", "INFLUX_BUCKET": "b"})


def test_read_env_file_ignores_comments(tmp_path):
    path = tmp_path / ".env"
    path.write_text("# comment\nINFLUX_ORG=n22\n\nINFLUX_TOKEN = abc\n", encoding="utf-8")
    assert ex.read_env_file(path) == {"INFLUX_ORG": "n22", "INFLUX_TOKEN": "abc"}
    assert ex.read_env_file(tmp_path / "missing") == {}


def test_batch_dir_finds_existing_batch(tmp_path):
    (tmp_path / "pilot").mkdir()
    (tmp_path / "calibration_normal").mkdir()
    assert ex.batch_dir("pilot", tmp_path) == tmp_path / "pilot"


@pytest.mark.parametrize("name", ["missing", "..", "../pilot", "pilot/.."])
def test_batch_dir_rejects_unknown_names(tmp_path, name):
    (tmp_path / "pilot").mkdir()
    with pytest.raises(ValueError, match="No batch"):
        ex.batch_dir(name, tmp_path)


def test_batch_dir_without_results_folder(tmp_path):
    with pytest.raises(ValueError, match="found: none"):
        ex.batch_dir("pilot", tmp_path / "results")


@pytest.mark.parametrize("run_id", ["../evil", "a/b", "", ".hidden", "a b"])
def test_read_runs_rejects_unsafe_run_ids(tmp_path, run_id):
    path = manifest(tmp_path, [row(run_id, 1, 2)])
    with pytest.raises(ValueError, match="run_id"):
        ex.read_runs(path)
