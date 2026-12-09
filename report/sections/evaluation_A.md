# Experimental Evaluation – Role A (Setup, Execution and Data Quality)

> **Author:** Role A (Hatice Kılıçer) · **Status:** Draft for team review · **Basis:** run manifests and logs of the batches `pilot`, `calibration_normal` and `evaluation_normal-N1-N2`, their CSV export (`analysis/export_runs.py`) and `metrics/metrics_summary.csv` (`analysis/metrics.py`).
> This file is a working source for the *Experimental Evaluation* section of the final report. It describes how the experiments were run and why their data can be trusted. Metric definitions, result tables and figures are in Role C's part, and the interpretation of the twin and detection results is in Role B's part. The procedure of a single run is described in `design_A.md`, Section 7, and the scenarios in Section 6; they are not repeated here.

---

## 1. Experimental Environment

All runs were executed on one Windows computer with Docker Desktop (Docker Engine 29.6.2). Each run used the services of the main `docker-compose.yml`: the Mosquitto broker, InfluxDB and `influx_writer`, the network impairment relay, the twin, the control service, the simulator and the fault injection service. The Node-RED dashboard was not part of the runs. Every batch rebuilt the images from the repository before its first run, so the code of a batch is identified by one commit of `main`:

| Batch | Commit of `main` | Twin and detection |
|---|---|---|
| `pilot` | `733f7cf` (PR #15) | Phase 2 twin, no detection |
| `calibration_normal` | `f75e72e` (PR #18) | Phase 3 twin with provisional thresholds (D-027) |
| `evaluation_normal-N1-N2` | `5b3f3e4` (PR #21) | Phase 3 twin with frozen thresholds; the values are identical to the calibration batch, only a comment changed in `config/tank_params.yaml` |

The computer was kept awake by the runner, and automatic operating-system and Docker updates were paused for the duration of the batches.

## 2. Run Plan

| Batch | Purpose | Scenarios | Network levels | Seeds | Runs |
|---|---|---|---|---|---|
| `pilot` | Check the runner on the real stack (D-024) | S1 | normal | 111 | 1 |
| `calibration_normal` | Data for tuning the detection thresholds (D-016) | S0–S3 | normal | 3 per scenario (101–133) | 12 |
| `evaluation_normal-N1-N2` | Reported results | S0–S3 | normal, N1, N2 | 5 per scenario (201–235) | 60 |

Calibration runs of the degraded network levels are optional (D-023) and were not executed: the thresholds were tuned on the normal network only, and the evaluation shows how they behave under N1 and N2. Each evaluation scenario of N1 and N2 used the same five seeds as its base scenario on the normal network, so the three levels can be compared pairwise (D-023). In total, every fault type was injected 15 times per network level.

## 3. Execution and Timeline

| Batch | Start (UTC) | End (UTC) | Runs ok | Run time | Wall-clock time |
|---|---|---|---|---|---|
| `pilot` | 2026-12-04 12:47 | 2026-12-04 13:02 | 1 of 1 | 0.25 h | 0.25 h |
| `calibration_normal` | 2026-12-04 15:28 | 2026-12-04 19:21 | 12 of 12 | 3.84 h | 3.88 h |
| `evaluation_normal-N1-N2` | 2026-12-04 21:38 | 2026-12-05 17:02 | 60 of 60 | 19.21 h | 19.40 h |

The order of the steps implements the separation of D-016:

1. **Calibration.** The 12 calibration runs were recorded with the provisional thresholds.
2. **Tuning and freezing.** Role B replayed the recorded telemetry and pump commands of these runs offline through the twin (`services/twin/dev/calibrate.py`), swept every setting, and froze the thresholds in PR #21, which was merged before the evaluation batch started. The replay refuses evaluation batches.
3. **Evaluation.** The 60 evaluation runs used seeds that had not been used for tuning or development.

All 73 runs ended with status `ok` on their first attempt; no run had to be repeated, and no batch was interrupted. The difference between wall-clock time and run time (0.19 h for 60 runs, about 11 s per run) is the time the runner needed to restart the services and check the seeds before each run.

## 4. Data Collection and Processing

During the runs, `influx_writer` stored every message of every contract topic in InfluxDB. The data carry no run identifier; the runner's manifest assigns them to runs by their wall-clock window (D-024). After the batch, `analysis/export_runs.py` wrote the data of each valid run to one CSV file per topic, 9 files per run and 540 files for the evaluation batch. It also added the scenario time `t_s`, which is zero at the `network/config` message of the fault injection service. `analysis/metrics.py` computed the metrics of D-021 from these files: the state error skips the first 5 s of a run, while alerts, synchronization lag and message loss use the whole scenario window. Detection times are measured from `faults/events`, for the pump failure from the first pump `ON` command in the fault window.

The raw data remain in the InfluxDB volume of the computer that ran the batches, and the manifests, logs, CSV export and metrics were shared with the team as archives. They are not part of the repository (`experiments/results/` is ignored by Git).

## 5. Data Quality and Realized Network Impairment

Before the metrics were used, the export was checked for completeness:

- **Run windows.** Every run lasted between 1.8 s and 3.8 s longer than its scenario (for example 901.8–903.8 s for 900 s scenarios); the extra time is the start-up of the fault injection container before scenario time zero.
- **Scenario markers.** Every run contained exactly one `network/config` message of the fault injection service, no fault event in S0 and exactly two (`STARTED` and `STOPPED`) in S1–S3.
- **Complete ground truth.** `tank/telemetry/raw` and `tank/groundtruth` had one sample per second for the whole window in every run (902–1804 samples).

The impairment realized by the relay during the evaluation matched its configuration:

| Network level | Configured | Mean message loss per scenario | Synchronization lag p95 (largest of the scenarios) |
|---|---|---|---|
| normal | 0 ms, 0 % | 0.0 % | 3 ms |
| N1 | 200 ± 50 ms, 5 % | 4.7–5.7 % | 248 ms |
| N2 | 500 ± 150 ms, 10 % | 9.8–10.9 % | 640 ms |

The loss of single runs scattered around the configured value, as expected for independent losses of 900 to 1800 messages (figure `report/figures/eval_message_loss.png`). The 95th percentile of the synchronization lag stayed just below the largest configured delay (250 ms for N1, 650 ms for N2); the time added by the broker and the twin is small compared with the relay delay (figure `report/figures/eval_sync_lag_cdf.png`). This repeats, during the actual experiments, the relay validation done before them (D-022).

Two further observations support the data:

- **No communication alerts.** No `TELEMETRY_TIMEOUT` alert was raised in any run, so even 10 % loss never interrupted the telemetry for 10 s, and every `DRY_RUN` alert of S3 matched a real dry run in the ground truth.
- **One missing twin sample.** In some N1 and N2 runs, `twin/state` had one sample fewer than `tank/telemetry`. The last telemetry message of the window arrived a few hundred milliseconds before the window closed, and the twin's answer to it was written just after the end of the window. The state error pairs twin and ground truth by `telemetry_seq`, so the missing sample does not affect any metric.

## 6. Threats to Validity of the Setup

- **One host.** All services ran on one computer under Docker Desktop. The results show the behaviour of the software under emulated impairment, not of a deployment with separate devices and a real network; on the other hand, all clocks were the same, so the lag measurements need no clock synchronization.
- **Number of runs.** Five seeds per scenario give 15 injections per fault type and network level. This is enough to check the fixed targets of D-021, which were all met, but not to estimate small differences between the network levels with high confidence.
- **Calibration on the normal network only.** The thresholds were tuned without degraded network data (D-023). The evaluation under N1 and N2 therefore tests the frozen thresholds on conditions they were not tuned for.
- **Alignment of random sequences.** The simulator starts a few seconds before scenario time zero, so paired runs share their random sequences but not their exact alignment with the fault window (D-024).
- **Synthetic faults and network model.** Faults are single-factor models injected by software [A3], [A6], losses are independent without bursts [A8], and delay and loss are drawn independently, while they are correlated in real networks [A10]. These limitations are described in `design_A.md`, Section 8.
