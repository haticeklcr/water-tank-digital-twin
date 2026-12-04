# Analysis

**Owner:** Role C

Two steps turn a batch of the experiment runner into the numbers of the report: `export_runs.py` copies the data of every run from InfluxDB to CSV files, and `metrics.py` computes the metrics from those files.

## Per-run CSV export (`export_runs.py`)

Exports the stored data of every experiment run to CSV files, one file per topic. It reads the manifest written by the experiment runner (D-024), keeps only runs with `status = ok`, and queries InfluxDB for the points inside each run window `[start_ms, end_ms]`. Metric scripts and the offline calibration of the detection thresholds (D-016) work on these files instead of querying InfluxDB again.

The data is read from the InfluxDB on the machine where the export runs, so it must run on the computer that ran the batch.

### Usage

From the repository root, with the stack's InfluxDB running:

```powershell
.venv\Scripts\python.exe -m pip install -r analysis\requirements.txt
.venv\Scripts\python.exe analysis\export_runs.py pilot
.venv\Scripts\python.exe analysis\export_runs.py calibration_normal --measurements twin_state tank_telemetry pump_command faults_events
```

| Option | Meaning |
|---|---|
| `batch` | Name of a batch folder in `experiments/results/` (the runner's `--batch`, e.g. `pilot`, `calibration_normal`); its `manifest.csv` is read and the files are written to its `export/` folder |
| `--measurements ...` | Only these measurements (default: all nine) |
| `--run-id ...` | Only these runs |

Only batch folders that exist in `experiments/results/` are accepted, and run IDs must consist of letters, digits, `_`, `.` and `-`, so the tool cannot read or write outside that folder.

InfluxDB access comes from `.env` (`INFLUX_PORT`, `INFLUX_TOKEN`, `INFLUX_ORG`, `INFLUX_BUCKET`); environment variables of the same name, and `INFLUX_URL`, take precedence.

### Output

```
experiments/results/<batch>/export/
  export_summary.csv            run_id, measurement, rows
  <run_id>/
    tank_telemetry.csv
    twin_state.csv
    ...
```

Measurement names follow D-019 (`tank/telemetry/raw` → `tank_telemetry_raw`). Each CSV has one row per message, sorted by time:

| Column | Meaning |
|---|---|
| `ts` | Payload `ts` (Unix ms) |
| `t_s` | Scenario time in seconds: `ts` minus the first `network/config` message with `source = fault_injection` in the run window (D-024); empty if that message is missing |
| `source`, `seq` | Envelope fields |
| others | All other tags and fields of the measurement as stored by `influx_writer` (D-019), for example `level_m`, `residual_m`, `received_ts`, `evidence_mean_residual_m` |

The folder `experiments/results/` is ignored by Git.

## Metrics (`metrics.py`)

Computes the evaluation metrics of every exported run of a batch. Run it after `export_runs.py`:

```powershell
.venv\Scripts\python.exe analysis\export_runs.py evaluation_normal
.venv\Scripts\python.exe analysis\metrics.py evaluation_normal
```

Output in `experiments/results/<batch>/metrics/`:

| File | Content |
|---|---|
| `metrics_runs.csv` | One row per run |
| `metrics_detections.csv` | One row per injected fault: reference time, matched alert, detection time |
| `metrics_summary.csv` | One row per scenario and network level: aggregates over the runs |

All metrics use the run window from scenario time `t_s = 0` to the scenario `duration_s`; the state error additionally skips the first `WARMUP_S` (5 s).

| Metric | Definition | Source files |
|---|---|---|
| State error | `abs(h_true - h_twin)` per telemetry message, paired by `telemetry_seq` of `tank/groundtruth` and `twin/state` (`level_est_m`); MAE, RMSE, max; also over the samples without an active fault | `tank_groundtruth`, `twin_state` |
| Synchronization lag | `sync_lag_ms` of `twin/state` (`ts` of the twin update minus `telemetry_ts`); mean and nearest-rank p95 | `twin_state` |
| Message loss | Share of `seq` values on `tank/telemetry/raw` that never arrive on `tank/telemetry` | `tank_telemetry_raw`, `tank_telemetry` |
| Threshold violations | Number of `overflow` and `dry_run` events in the ground truth (false → true) and their total duration | `tank_groundtruth` |
| Detection time | First `RAISED` alert of the same type while the fault is active (between the reference time and `STOPPED`), minus the reference time. Reference: `STARTED` in `faults/events` (D-007); for `PUMP_FAILURE` the first pump `ON` command inside the fault window (D-021), or `STARTED` if the window contains no `ON` command (column `reference` = `fault_start_no_pump_on`). `detection_from_fault_start_s` is always measured from `STARTED` | `faults_events`, `alerts`, `pump_command` |
| False alarms and precision | Over the fault alerts `LEAK`, `STUCK_SENSOR` and `PUMP_FAILURE` only (D-021): a fault alert is true if an injected fault of the same type is active, or stopped less than `DETECTION_GRACE_S` (30 s) earlier; otherwise it is a false alarm. Reported as count, per hour, and precision = true fault alerts / fault alerts | `alerts`, `faults_events` |
| Other alerts | `OVERFLOW` and `DRY_RUN` report real limit violations and are counted separately; `limit_alerts_unconfirmed` counts those without the same violation in the ground truth within 10 s. `TELEMETRY_TIMEOUT` alerts are counted separately. `alerts_raised_all` counts every type (target for S0: 0) | `alerts`, `tank_groundtruth` |

Numbers in the report come only from evaluation batches (D-016); calibration and pilot batches are for development.

## Tests

```powershell
Set-Location analysis
..\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
..\.venv\Scripts\python.exe -m pytest
```
