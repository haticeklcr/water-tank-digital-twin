# Experiment Runner

**Owner:** Role A · **Decision:** D-024 · **Open issue:** 11

Runs a batch of scenarios from `experiments/scenarios/` one after another on the Docker Compose stack, without supervision. Every run starts from a fresh simulator, relay, twin and control service with the run seed, and is recorded in a manifest that tells the metric scripts which time window belongs to which run.

The runner runs on the host, not in a container, because it controls Docker Compose.

## Requirements

- Docker Desktop running, `.env` in the repository root (see `.env.example`)
- `docker-compose.yml` passes `RANDOM_SEED` to `simulator` and `network_impairment`; the runner checks this before each run and refuses to start a run without it
- Python 3.10 or newer with `requirements.txt` (the project `.venv` already has it)

## Usage

```powershell
cd D:\projects\water-tank-digital-twin
.\.venv\Scripts\Activate.ps1
Push-Location experiments\runner
python -m experiment_runner --set calibration --level normal --dry-run
python -m experiment_runner --set calibration --level normal
Pop-Location
```

| Option | Meaning |
|---|---|
| `--set calibration\|evaluation` | Seed set (D-016) |
| `--level normal N1 N2` | Network levels (D-023); `normal` means the v1 files `s0`–`s3` |
| `--scenario s1_leak.yaml ...` | Only these scenario files |
| `--seed 111 ...` | Only these seeds |
| `--batch <name>` | Batch name; default `<set>_<levels>`, for example `evaluation_N1` |
| `--dry-run` | Print the runs and the estimated time, then exit |
| `--skip-build` | Do not rebuild the images before the batch |

Planned batches:

| Batch | Command | Runs | Estimated time |
|---|---|---|---|
| Pilot | `--set calibration --level normal --scenario s1_leak.yaml --seed 111 --batch pilot` | 1 | 16 min |
| Calibration | `--set calibration --level normal` | 12 | 4.0 h |
| Evaluation, normal network | `--set evaluation --level normal` | 20 | 6.6 h |
| Evaluation, N1 | `--set evaluation --level N1` | 20 | 6.6 h |
| Evaluation, N2 | `--set evaluation --level N2` | 20 | 6.6 h |

Calibration runs of N1 and N2 are optional (D-023) and only needed if Role B tunes network-specific behaviour.

## What happens

Before the batch:

1. `docker info`, then the images are rebuilt, including `fault_injection` (profile `experiment`, which `docker compose up --build` does not build)
2. All scenario files and the seed rules are validated with `fault_injection --validate`
3. Mosquitto, InfluxDB and `influx_writer` are started if they are not running

For each run:

1. The retained `network/config` is cleared, so that the relay starts with the values in `config/tank_params.yaml` instead of the previous run's settings
2. `network_impairment`, `twin` and `control` are recreated with `RANDOM_SEED=<seed>`, then `simulator`; the tank starts again at `initial_level_m`
3. The runner checks that `RANDOM_SEED` is set in the simulator and relay containers
4. `fault_injection` replays the scenario; its output goes to `logs/<run_id>.log`
5. One row is appended to the manifest

After the batch the retained `network/config` is cleared and the relay is recreated, so the stack returns to the normal network. On Windows the runner keeps the computer from going to sleep while the batch runs; the screen may still turn off.

## Results

```
experiments/results/<batch>/
  manifest.csv
  logs/<run_id>.log
```

The folder is ignored by Git. Manifest columns:

| Column | Meaning |
|---|---|
| `run_id` | `<cal\|eval>-<scenario_id>-<seed>`, for example `eval-N1-S1-211` |
| `batch`, `seed_set`, `scenario_file`, `scenario_id`, `level`, `seed` | Selection |
| `delay_ms`, `jitter_ms`, `loss_pct`, `duration_s` | Scenario settings |
| `start_ms`, `end_ms` | Wall-clock window (Unix ms) around the `fault_injection` run |
| `status` | `ok`, `failed`, `timeout`, `incomplete` (scenario stopped early) or `interrupted` |
| `exit_code`, `note` | Exit code of `fault_injection` and the reason for a status other than `ok` |

Metric scripts use only rows with `status = ok`. Inside the window, scenario time `t = 0` is the `network/config` message with `source = fault_injection`, and fault times come from `faults/events` (D-007).

## Interruptions

The same command continues an interrupted batch: runs with `status = ok` are skipped, every other run is repeated, and earlier rows stay in the manifest as history. The batch stops after three failed runs in a row, for example when Docker Desktop has stopped. `Ctrl+C` stops the current run and records it as `interrupted`.

Exit codes: `0` all runs ok, `1` some runs not ok, `2` invalid selection or failed preflight, `130` interrupted.

## Tests

```powershell
Push-Location experiments\runner
python -m pytest
Pop-Location
```

The tests replace Docker with a fake shell; the pilot run checks the runner against the real stack.
