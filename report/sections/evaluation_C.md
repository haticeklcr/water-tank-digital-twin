# Experimental Evaluation – Role C (Metrics, Results and Figures)

> **Author:** Role C (Ceyda Erginyürek) · **Status:** Draft for team review · **Basis:** `metrics/metrics_summary.csv`, `metrics_runs.csv` and `metrics_detections.csv` of the batch `evaluation_normal-N1-N2` (60 of 60 runs `ok`), computed by `analysis/metrics.py`; figures drawn by `analysis/plots.py` and stored in `report/figures/eval_*.png`.
> This file is a working source for the *Experimental Evaluation* section of the final report. It defines the metrics, checks the objectives of D-021 and reports the results. The setup, execution and data quality (including the realized message loss and synchronization lag per network level) are in `evaluation_A.md`; the interpretation of the twin and detection results is in `evaluation_B.md`. Only evaluation seeds are reported (D-016).

---

## 1. Metrics

All metrics are computed per run from the CSV export of the run (`analysis/export_runs.py`) and then summarized per scenario and network level (5 runs each). Time is the scenario time `t_s`, which is zero at the `network/config` message of the fault injection service; every metric uses the window from 0 to the scenario duration.

| Metric | Definition | Summary per scenario and level |
|---|---|---|
| State error | `|h_true − h_twin|` for each telemetry message, pairing `tank/groundtruth` and `twin/state` (`level_est_m`) by `telemetry_seq`; the first 5 s of a run are skipped (twin start-up). Also computed over the *fault-free* samples, i.e. those outside the active fault window (including the time after the fault has stopped) | Mean of the run MAEs; maximum over all runs |
| Synchronization lag | `sync_lag_ms` of `twin/state`: time of the twin update minus `telemetry_ts` of the telemetry it is based on | Mean of the run means; largest run p95 (nearest rank) |
| Message loss | Share of `seq` values of `tank/telemetry/raw` (simulator output) that never arrive on `tank/telemetry` (relay output) | Mean over runs |
| Threshold violations | Number of `overflow` and `dry_run` events in the ground truth (change from false to true) and their total duration | Sum over runs |
| Detection time | First `RAISED` alert of the same type while the fault is active, minus a reference time. Reference: `STARTED` in `faults/events`; for `PUMP_FAILURE` the first pump `ON` command inside the fault window (D-021). The time from `STARTED` is reported for every fault as well | Detected / injected; mean and maximum |
| False alarms and precision | Over the fault alerts `LEAK`, `STUCK_SENSOR`, `PUMP_FAILURE`: an alert is true if a fault of the same type is active or stopped less than 30 s earlier, otherwise false. Precision = true fault alerts / fault alerts | Sum; per hour; precision |
| Other alerts | `OVERFLOW` and `DRY_RUN` report real limit violations and are counted separately, together with those that have no matching violation in the ground truth within 10 s (*unconfirmed*); `TELEMETRY_TIMEOUT` alerts are counted separately; all alert types together give the S0 alert count | Sum |

The tail of the synchronization lag (p95) is reported instead of only the mean, because rare delays decide how up to date the twin is [C10].

## 2. Objectives of D-021

All objectives were fixed before the evaluation runs (D-021) and are checked on the 5 evaluation runs of each scenario.

| Objective | Target | Result | Met |
|---|---|---|---|
| State error, S0, normal network | MAE < 1 cm, max < 3 cm | MAE 0.82 mm, max 3.8 mm | Yes |
| Detection rate, normal network | 15 of 15 | 15 of 15 | Yes |
| Leak detection time (S1) | mean ≤ 60 s, max ≤ 90 s | mean 38.6 s, max 39.0 s | Yes |
| Stuck sensor detection time (S2) | mean ≤ 20 s, max ≤ 30 s | mean 3.0 s, max 3.0 s | Yes |
| Pump failure detection time (S3), from the first `ON` | mean ≤ 30 s, max ≤ 60 s | mean 16.0 s, max 16.0 s | Yes |
| Alerts in S0 (2.5 h) | 0 (< 0.4 per hour) | 0 | Yes |
| Precision of fault alerts (S1–S3) | ≥ 0.9 | 1.0 (15 of 15 fault alerts true) | Yes |
| Synchronization lag p95, S0, normal network | < 100 ms | 3 ms | Yes |
| Detection rate under N1 | 15 of 15 | 15 of 15 | Yes |
| Detection rate under N2 | reported, no target | 15 of 15 | – |

Under N1 and N2, too, the S0 runs raised no alert and every fault alert was true (0 false alarms in all 60 runs).

## 3. Results

### 3.1 State error

Table 1 – State error in mm per scenario and network level (5 runs each). Fault-free: samples outside the active fault window.

| Scenario | Level | MAE | RMSE | Max | MAE fault-free | Max fault-free |
|---|---|---|---|---|---|---|
| S0 | normal | 0.82 | 1.01 | 3.8 | 0.82 | 3.8 |
| S0 | N1 | 0.95 | 1.21 | 4.9 | 0.95 | 4.9 |
| S0 | N2 | 1.09 | 1.36 | 5.0 | 1.09 | 5.0 |
| S1 (leak) | normal | 16.0 | 26.4 | 51.6 | 2.6 | 47.5 |
| S1 (leak) | N1 | 15.7 | 25.6 | 52.7 | 2.7 | 46.3 |
| S1 (leak) | N2 | 15.4 | 25.2 | 54.6 | 2.7 | 45.2 |
| S2 (stuck sensor) | normal | 1.15 | 1.56 | 6.5 | 0.89 | 6.5 |
| S2 (stuck sensor) | N1 | 1.27 | 1.71 | 7.2 | 1.04 | 5.2 |
| S2 (stuck sensor) | N2 | 1.51 | 2.22 | 12.4 | 1.19 | 12.4 |
| S3 (pump failure) | normal | 63.9 | 120.9 | 248.5 | 5.6 | 237.6 |
| S3 (pump failure) | N1 | 61.6 | 117.0 | 257.2 | 5.4 | 230.7 |
| S3 (pump failure) | N2 | 60.1 | 114.2 | 254.8 | 5.4 | 226.6 |

MAE and RMSE are means of the run values; the maxima are over all 5 runs. In S0 the error grows slightly from the normal network to N2 but stays below 5 mm in every run, far below the targets of D-021, which apply to the normal network only. In S1 and S3 the error is dominated by the fault: the twin's model does not contain the leak or the failed pump. The fault-free MAE stays at a few millimetres, while the fault-free maximum is large because the fault-free samples include the time right after the fault has stopped. The error in S3 is the largest of all scenarios (about 25 cm at most); `evaluation_B.md` explains this behaviour of the twin.

### 3.2 Fault detection

Table 2 – Detection per fault type and network level (5 injections each).

| Fault | Level | Detected | Mean (s) | Min (s) | Max (s) | From fault start, mean (s) | From fault start, max (s) |
|---|---|---|---|---|---|---|---|
| Leak (S1) | normal | 5 / 5 | 38.6 | 37.0 | 39.0 | 38.6 | 39.0 |
| Leak (S1) | N1 | 5 / 5 | 38.6 | 37.2 | 40.2 | 38.6 | 40.2 |
| Leak (S1) | N2 | 5 / 5 | 38.5 | 37.4 | 40.4 | 38.5 | 40.4 |
| Stuck sensor (S2) | normal | 5 / 5 | 3.0 | 3.0 | 3.0 | 3.0 | 3.0 |
| Stuck sensor (S2) | N1 | 5 / 5 | 3.2 | 3.2 | 3.2 | 3.2 | 3.2 |
| Stuck sensor (S2) | N2 | 5 / 5 | 3.3 | 2.5 | 3.6 | 3.3 | 3.6 |
| Pump failure (S3) | normal | 5 / 5 | 16.0 | 16.0 | 16.0 | 145.8 | 147.0 |
| Pump failure (S3) | N1 | 5 / 5 | 16.2 | 16.0 | 17.0 | 147.0 | 150.2 |
| Pump failure (S3) | N2 | 5 / 5 | 16.1 | 16.0 | 16.3 | 147.7 | 149.6 |

For leak and stuck sensor the reference is the fault start, so both columns are equal. For the pump failure the reference is the first pump `ON` command inside the fault window (D-021); in every S3 run the pump was off when the fault started, so the time from the fault start (about 146 s) mainly measures how long the control loop kept the pump off. Every fault was detected while it was active, and the network impairment changed the mean detection time by at most 0.3 s. One N2 stuck-sensor detection (2.5 s) was faster than every normal-network detection; `evaluation_B.md` discusses it.

### 3.3 Alerts and threshold violations

Table 3 – Alerts and ground-truth threshold violations, summed over the 5 runs of each scenario, for each network level (normal / N1 / N2).

| Scenario | All alerts | Fault alerts | False alarms | Precision | Limit alerts (unconfirmed) | Telemetry timeouts | Threshold violations (total duration) |
|---|---|---|---|---|---|---|---|
| S0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | – | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| S1 | 5 / 5 / 5 | 5 / 5 / 5 | 0 / 0 / 0 | 1.0 / 1.0 / 1.0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| S2 | 5 / 5 / 5 | 5 / 5 / 5 | 0 / 0 / 0 | 1.0 / 1.0 / 1.0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| S3 | 10 / 10 / 10 | 5 / 5 / 5 | 0 / 0 / 0 | 1.0 / 1.0 / 1.0 | 5 (0) / 5 (0) / 5 (0) | 0 / 0 / 0 | 5 dry runs (1012 / 1008 / 1007 s) |

Each S1 and S2 run raised exactly one alert, the correct fault alert. Each S3 run raised two: the `PUMP_FAILURE` alert and one `DRY_RUN` alert. Every `DRY_RUN` alert matched a real dry run in the ground truth (0 unconfirmed); the failed pump let the tank run dry for about 200 s per run, which is a consequence of the injected fault, not of the twin or the control logic. No overflow occurred in any run, and no `TELEMETRY_TIMEOUT` alert was raised even under N2.

## 4. Figures

| Figure | File | Content |
|---|---|---|
| C-1 | `eval_detection_time.png` | Detection time per run for each fault type and network level (box and single runs); pump failure from the first `ON` command |
| C-2 | `eval_sync_lag_cdf.png` | Distribution (empirical CDF) of the synchronization lag of all twin updates per network level, log scale, with the p95 line |
| C-3 | `eval_message_loss.png` | Message loss per run and network level against the configured loss |
| C-4 | `eval_state_error.png` | State error of all samples per scenario and network level (whiskers: min and max), log scale, with the S0 targets |
| C-5 | `eval_example_S1-211.png` | Example run S1 (leak, normal network, seed 211): true, measured and estimated level, fault window, alert, pump state |
| C-6 | `eval_example_S2-221.png` | Example run S2 (stuck sensor, seed 221) |
| C-7 | `eval_example_S3-231.png` | Example run S3 (pump failure, seed 231), including the `DRY_RUN` alert |

Figures C-2 and C-3 support the data-quality section of `evaluation_A.md`; C-1 and C-4 to C-7 support Sections 3.1 to 3.3 and the interpretation in `evaluation_B.md`. All figures can be regenerated from the batch with `python analysis/plots.py evaluation_normal-N1-N2`.

## 5. Limitations of the Metrics

- **Five runs per cell.** Means and maxima over 5 runs show that the targets were met with a wide margin, but they are not enough for confidence intervals or for testing small differences between network levels (see `evaluation_A.md`, Section 6).
- **Fault-free state error.** The fault-free samples include the recovery after a fault stops, so their maximum reflects the twin's recovery and not only steady-state accuracy.
- **Pump failure reference.** The detection time from the first `ON` command depends on the control loop: if the pump never switched on during a fault, the metric would fall back to the fault start (this did not happen in any run).
- **Single host clock.** Synchronization lag is measured with timestamps of one host clock, which makes it exact here but does not include clock offsets that separate devices would have.
