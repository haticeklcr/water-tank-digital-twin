# Analysis

**Owner:** Role C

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

### Tests

```powershell
Set-Location analysis
..\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
..\.venv\Scripts\python.exe -m pytest
```
