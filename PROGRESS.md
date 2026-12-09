# Progress

> Each member edits **only their own role section** (Section 4). Sections 1–3 are updated at the end of each phase by the member who closes the phase, through a pull request.

**Final submission and presentation date:** TBD

---

## 1. Phase Status

| Phase | Scope | Owner(s) | Status | Closed on |
|---|---|---|---|---|
| 0 | Repository skeleton, interface contract, mock tools | All (skeleton built by A) | Done | 2026-11-29 |
| 1 | Walking skeleton (end-to-end data flow) | All | Done | 2026-12-09 |
| 2 | Tank model, twin prediction, hysteresis control | A, B | In progress | |
| 3 | Fault injection and detection | A, B | In progress | |
| 4 | Network degradation (delay, loss) | A, C | Done | 2026-12-04 |
| 5 | Experiments, metrics, plots | C (lead), all | Done | 2026-12-09 |
| 6 | Report, presentation, demo | All | In progress | |

### Phase 0 – Definition of Done
- [x] Repository structure created
- [x] `CONTRACT.md` v0.1 drafted
- [x] `CONTRACT.md` approved by A, B and C
- [x] `config/tank_params.yaml` drafted
- [x] Docker Compose runs Mosquitto (healthy)
- [x] `samples/` and `tools/mock_publisher.py` validated against the contract
- [x] `PROGRESS.md` and `DECISIONS.md` created
- [x] Skeleton merged into `main` through a reviewed pull request (#1)

### Phase 1 – Definition of Done
- [x] `docker compose up` starts all services from the main `docker-compose.yml` (PR #7, PR #15)
- [x] Telemetry reaches the twin (`twin/state` with `telemetry_seq` in all 60 evaluation runs)
- [x] Telemetry is written to InfluxDB (`influx_writer`, D-019; complete export of all evaluation runs)
- [x] The live level is shown in Node-RED (dashboard, D-026; check on 2026-12-09, Section 5)

### Phase 5 – Definition of Done
- [x] All scenarios run: S0–S3 under normal, N1 and N2 with 5 evaluation seeds each, 60 of 60 runs `ok` (`evaluation_A.md`)
- [x] Result tables and figures produced (`analysis/metrics.py`, `analysis/plots.py`; `evaluation_C.md`, `report/figures/eval_*.png`)
- [x] Every number traceable to a run: `metrics_runs.csv` and `metrics_detections.csv` list each value with its `run_id`, and the manifest links each run to its seed and time window (D-024)
- [x] Objectives of D-021 checked: all met (`evaluation_C.md`, Section 2)

### Phase 4 – Definition of Done
- [x] Delay and loss can be changed while the system runs (retained `network/config`; switch check in D-022)
- [x] Message loss is measured (relay validation and end-to-end check: the twin's `missed_messages` equals the relay's drops)
- [x] Synchronization lag is measured (relay validation; twin `sync_lag_ms` under normal network and N1, D-022)
- [x] Network scenarios for Phase 5 defined and validated (D-023, 12/12 files)
- [x] All services run from the main `docker-compose.yml`; overlay removed (D-015)

---

## 2. Requirement Traceability

Status values: `Not started` · `In progress` · `Done`. Evidence is a file, commit, pull request or figure.

### 2.1 Proposal commitments

| ID | Commitment | Status | Evidence |
|---|---|---|---|
| P1 | End-to-end pipeline: sensing (simulated), connectivity (MQTT), processing (twin, control), visualization/actuation (dashboard, virtual pump) | In progress | `CONTRACT.md` (PR #1); simulator → relay → `tank/telemetry` (PR #3); control service tested by B against the simulator |
| P2 | Containerized, reproducible deployment with Docker Compose | Done | All services in `docker-compose.yml` (PR #7, PR #15); hash-locked images (D-017); Node-RED with `npm ci` (D-026); `architecture_C.md` |
| P3 | Tank Simulator Service publishing telemetry every second | Done | `services/simulator/` (PR #3); 58 unit tests (PR #4) |
| P4 | Digital Twin Service comparing its model with incoming readings | In progress | `services/twin/` Phase 1 version: prediction, residual, gap counting, `sync_lag_ms` (PR #6) |
| P5 | Control Service with hysteresis-based feedback control | In progress | `services/control/` (PR #6); 30-minute S0 run pending |
| P6 | Fault Injection Service: leak, stuck sensor, pump failure, delay, packet loss | Done | Leak, stuck sensor, pump failure: `services/fault_injection/`, `services/simulator/simulator/faults.py` (PR #4). Delay, jitter and loss: relay v1 in `services/network_impairment/` (D-022), validated live (D-022, run 2) |
| P7 | InfluxDB storage of telemetry, twin state and alerts | Done | InfluxDB 2.7 and `services/influx_writer/` storing every contract topic (PR #5, D-018, D-019); used for all 73 experiment runs |
| P8 | Node-RED dashboard: level, pump state, twin deviation, alerts | Done | `nodered/` (D-026): level chart and gauge, pump state, residual, sync lag, twin health (PR #15); alerts panel (PR #19) |
| P9 | Automatic detection of leak, stuck sensor and pump failure | Not started | |
| P10 | Experiments under normal and degraded network conditions | Done | Scenario set v1 S0–S3 (D-016, PR #4) and network set v2 N1-S0 … N2-S3 with paired seeds (D-023); experiment runner with seed check and run manifest (`experiments/runner/`, D-024); evaluation batch 60 of 60 runs `ok` (`evaluation_A.md`) |
| P11 | Metric: state error between tank and twin | Done | Ground truth on `tank/groundtruth` (D-004, PR #3); target in D-021; `analysis/metrics.py`; results in `evaluation_C.md`, Table 1 |
| P12 | Metric: synchronization lag | Done | `sync_lag_ms` in `twin/state` (PR #6); relay delay validated (D-022); end-to-end twin lag: normal network p95 3 ms, N1 mean 203.8 ms, p95 247 ms (D-022, 2026-12-04); evaluation: p95 3 / 248 / 640 ms for normal / N1 / N2 (`evaluation_A.md`, `eval_sync_lag_cdf.png`) |
| P13 | Metric: threshold violations (overflow, dry-run) | Done | `overflow` and `dry_run` flags in `tank/groundtruth` (PR #3); `analysis/metrics.py`; results in `evaluation_C.md`, Table 3 |
| P14 | Metric: fault detection time and false alarm rate | Done | Authoritative fault times on `faults/events` (D-007, PR #4); targets in D-021; `analysis/metrics.py`; results in `evaluation_C.md`, Tables 2 and 3 |
| P15 | Final report: architecture, tech stack, design justification, result graphs, limitations | In progress | Section drafts in `report/sections/` (A: related work, design, implementation, evaluation; B: related work; C: related work, architecture, evaluation); figures in `report/figures/`; `DECISIONS.md` |
| P16 | Source code and live demo | Not started | |

### 2.2 Instructor requirements (practical implementation)

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| R1 | Working prototype demonstrating the end-to-end IoT pipeline | In progress | See P1 |
| R2 | System architecture, technology stack and justified design decisions | In progress | `README.md`, `CONTRACT.md`, `DECISIONS.md`, `experiments/scenarios/README.md`, `report/sections/architecture_C.md` |
| R3 | Evaluation criteria and experimental results | Done | Metric definitions and targets (D-021); evaluation batch 60 of 60 runs; all D-021 objectives met (`evaluation_A.md`, `evaluation_C.md`) |
| R4 | Originality: no copied or cloned code | In progress | All code written by the team; SonarCloud analysis on every pull request (D-020) |

### 2.3 Rubric

| Criterion | Points | Status | Evidence |
|---|---|---|---|
| Problem Definition and Objectives | 10 | In progress | Measurable objectives accepted (D-021) |
| Literature and Technical Background | 15 | In progress | `report/references.bib`: 33 verified entries with DOI; Role A 10 cited in `related_work_A.md` (+1 backup), Role B 12 in `related_work_B.md` (PR #22), Role C 10 in `related_work_C.md` (PR #27) |
| System Design and Methodology | 20 | In progress | `CONTRACT.md`, `DECISIONS.md`; Role A part in `report/sections/design_A.md` (tank, sensor, fault and network models, scenario design; experiment procedure after the pilot run) |
| Implementation or Reproduction | 25 | In progress | PR #1–#10 merged; all services in `docker-compose.yml`; unit tests: simulator 58, relay 41, fault injection 51, experiment runner 28, influx_writer 34, control 30, twin 24; 12/12 scenario files valid |
| Experimental Evaluation | 15 | In progress | Scenario sets v1 and v2 with separate calibration and evaluation seeds (D-016, D-023); relay validated live against fixed criteria (D-022); evaluation batch 60 of 60 runs, all D-021 objectives met; `evaluation_A.md`, `evaluation_C.md`, figures `eval_*.png`; interpretation by B pending |
| Originality and Technical Contribution | 10 | In progress | Own tank model, fault injection pipeline and network impairment relay; twin model: Role B |
| Final Presentation and Teamwork | 5 | In progress | Git history, pull request reviews (PR #1–#10), decisions accepted by the team, this file |

---

## 3. Open Issues

| # | Issue | Owner | Status |
|---|---|---|---|
| 1 | Approve `CONTRACT.md` v0.1 and resolve its open questions (Section 5) | A, B, C | Closed |
| 2 | Choose the network impairment method (`DECISIONS.md` D-008) | A, C | Closed |
| 3 | Decide the control input: measured level or twin estimate (`DECISIONS.md` D-009) | B | Closed |
| 4 | Set the final submission and presentation date | All | Open |
| 5 | Shared ruff configuration at the repository root (suggested by B in PR #3) | C | Closed (`ruff.toml`, PR #31; the 5 remaining findings are fixed by their owners: 3 by A, 2 by B) |
| 6 | Decide whether the SonarCloud quality gate is required for every pull request | All | Closed (D-020) |
| 7 | Accept D-016, D-017 and D-020 | B | Closed (accepted by B in the PR #4 review) |
| 8 | Agree on a state error target for the twin (Phase 2 DoD; proposal: MAE < 1 cm, max < 3 cm) | B | Closed (agreed by B in the PR #4 review for S0: MAE < 1 cm, max < 3 cm of `\|h_true − level_est_m\|`; B records the decision in her pull request) |
| 9 | Agree on measurable objectives: detection time per fault type, detection rate, false alarm rate, synchronization lag (proposal: D-021); fix them before any evaluation run | A, B | Closed (D-021 accepted on 2026-12-04) |
| 10 | Literature: at least 3 verified references per member, 8–10 in total (current: A 10 + 1 backup, B 12, C 10) | C | Closed (PR #27; 33 entries) |
| 11 | Experiment runner: each run must start the simulator and the relay with the run seed (`RANDOM_SEED`) before the scenario is replayed; `fault_injection` only logs the seeds (raised by B in the PR #4 review). The evaluation runs exceed 13 h in total, so the runner must work unattended (C, 2026-12-04) | A, C | Closed (runner in `experiments/runner/`, D-024; pilot run passed on 2026-12-04) |
| 12 | Accept D-021 (B), D-022 (C) and D-023 (A, B, C; amends D-016) | B, C | Closed (accepted on 2026-12-04) |
| 13 | Pass `RANDOM_SEED: ${RANDOM_SEED:-}` to `simulator` and `network_impairment` in `docker-compose.yml`, and accept D-024 | C | Closed (PR #15; D-024 accepted on 2026-12-04) |

---

## 4. Role Sections

### Role A – Simulation & Fault (Hatice Kılıçer)
- **Current phase / step:** Phase 5 · Step 5.3 (pilot run done); next Step 5.4 (calibration batch)
- **Done:**
  - Repository skeleton, `.gitattributes`, `.gitignore`, `README.md`
  - `CONTRACT.md` v0.1 draft and `config/tank_params.yaml`
  - Docker Compose with Mosquitto (healthcheck, configurable host port)
  - `samples/` (8 files) and `tools/mock_publisher.py`
  - `PROGRESS.md`, `DECISIONS.md`, pull request and issue templates
  - Phase 0 pull request #1 approved by B and C and merged
  - Literature review: 10 sources in `report/sections/related_work_A.md` and `report/references.bib` (PR #2; [A6]–[A10] added after the evaluation runs, full text read)
  - Report draft `report/sections/evaluation_A.md`: experimental environment, run plan, timeline of pilot, calibration and evaluation (73 of 73 runs ok), data collection, data quality and realized impairment, threats to validity of the setup
  - Simulator service: validated config, tank and sensor models with fault hooks, MQTT loop (`tank/telemetry/raw`, `tank/groundtruth`, `pump/command`), 38 unit tests, Docker image
  - Network impairment relay v0 (pass-through), 6 unit tests, Docker image
  - `compose.dev.yml` overlay and service READMEs with a compose snippet for Role C
  - Phase 1 PR #3 approved by B and merged; B ran the control service against the simulator (pump ON at 0.5992 m, level +6 mm/s)
  - Fault scenario set v1 (S0 baseline, S1 leak, S2 stuck sensor, S3 pump failure) with calibration and evaluation seeds (D-016)
  - Simulator: faults applied from `faults/control`, authoritative `faults/events`, `active_faults` in ground truth, `RANDOM_SEED`; 58 unit tests
  - Fault injection service: scenario validation and replay, Docker image with compose profile `experiment`; 23 unit tests
  - SonarCloud findings of PR #3 fixed (D-017, `logging.exception`, split assertions)
  - Phase 3 PR #4 approved by B and merged; D-016, D-017 and D-020 accepted by B
  - Measurable objectives proposed (D-021, open issue 9); requirement traceability and phase status updated
  - Relay v1 (D-022): Bernoulli loss, uniform jitter, order-preserving delay queue, seeded RNG, runtime settings from the retained `network/config`; heartbeat health check, simulator waits for a healthy relay; 40 unit tests
  - Network scenario set v2 (D-023): S0–S3 at N1 and N2 with paired seeds; validator checks the seed rules and restricts scenario paths to the scenarios folder (SonarCloud finding of PR #4); fault injection waits for broker confirmation before exiting; 51 unit tests
  - Live validation of the relay against D-022: run 1 (host observer) failed one check because of the host port forwarding, run 2 (observer in the Docker network) passed all 16 checks
  - Reviews: PR #5 (InfluxDB, C) and PR #6 (control and twin, B) approved; Role C compose integration reviewed (relay needs the config mount for v1)
  - Phase 4 PR #9 approved by C and merged (SonarCloud quality gate passed, 0 issues); D-021, D-022 and D-023 accepted by the team
  - Compose integration PR #7 approved; end-to-end check on `main` with all seven services under normal network and N1 (D-022); `compose.dev.yml` removed (D-015)
  - Phase 4 closure PR #10 approved by B and merged
  - Experiment runner (D-024): fresh services and seed check per run, run manifest, resume, sleep prevention on Windows; 28 unit tests
  - PR #11 (experiment runner) approved by B and merged; report draft `report/sections/design_A.md`, Sections 1–6 and 8
  - PR #14 (report draft) approved by B and merged; reviews of PR #13 (B, D-025) and PR #15 (C, dashboard and `RANDOM_SEED`)
  - Pilot run with the experiment runner on the real stack (S1, seed 111, batch `pilot`): status `ok`, seed applied, scenario replayed completely, network settings restored (D-024); `design_A.md` Section 7
- **Next:** calibration batch (normal network, 12 runs, 4.0 h) once B's Phase 3 twin with detection is merged (only the thresholds may change after calibration, D-016) and C's per-run export (`analysis/export_runs.py`) is available
- **Blocked by:** B's Phase 3 pull request and C's export for the calibration batch
- **References added:** 5 / 3, plus 2 verified backups (`report/references.bib`, `report/sections/related_work_A.md`)

### Role B – Twin & Control (Esma)
- **Current phase / step:** Phase 6 (report sections); Phases 1–3 work of Role B complete
- **Done:**
  - Phase 0: `CONTRACT.md` v0.1 reviewed and approved; D-009 (control input) decided
  - Reviews: PR #3, PR #4, PR #11, PR #14 and PR #20 approved; D-014, D-016, D-017, D-020, D-021 and D-023 accepted (D-021 with a clarification on alert types for precision)
  - Phase 1 (PR #6, merged): control service (hysteresis on the measured level, one command per switch with retry after 5 s), twin service (Euler prediction, residual, `seq` gap counting, restart detection, `sync_lag_ms`, `twin/state`), shared runtime helpers in `services/common/` (`wt_common`), hash-locked Docker images (D-017), 62 unit tests; SonarCloud findings fixed
  - Phase 2 (PR #13, merged): scalar Kalman correction in the twin (D-025); control ignores duplicate, out-of-order and stale telemetry (> 3 s) and logs telemetry gaps; manual-override limitation documented (issue #12)
  - Phase 3: fault detection in `services/twin/detection.py` (D-027): STUCK_SENSOR, PUMP_FAILURE, LEAK, OVERFLOW, DRY_RUN, TELEMETRY_TIMEOUT on `alerts` (QoS 1) and `health` in `twin/state`; prediction only during a stuck sensor; pump switch aligned to the tank step (correction in D-025); development tool runs the scenario files with network delay; development seeds 1–20 on all 12 scenarios: 0 alerts in S0, 0 of 180 faults missed, detection LEAK ≤ 41.2 s, STUCK_SENSOR ≤ 4.6 s, PUMP_FAILURE ≤ 17.1 s; live Docker check with a stuck sensor (raised after about 4 s, cleared about 10 s after the repair); twin 65, common 9 and control 35 unit tests
  - Phase 3 · Step 3.5 (PR #21, merged): calibration batch `calibration_normal` replayed offline with `services/twin/dev/calibrate.py`; 12 of 12 runs: 0 missed, 0 unexpected fault alerts, LEAK 38.0 / 39.0 s, STUCK_SENSOR 3.0 s, PUMP_FAILURE 16.0 s; thresholds frozen unchanged with their margins (D-027)
  - Phase 5: evaluation batch `evaluation_normal-N1-N2` (60 of 60 runs ok, seeds 201–235) checked against D-021 with C's `analysis/metrics.py`; all targets met: S0 state error 0.8 / 3.8 mm (normal), 15 of 15 faults detected at every network level, LEAK mean 38.5–38.6 s (max 40.4 s), STUCK_SENSOR 3.0–3.3 s (max 3.6 s), PUMP_FAILURE 16.0–16.2 s from the first ON (max 17.0 s), 0 false alarms and precision 1.0, sync lag p95 3 ms on the normal network; every DRY_RUN alert in S3 confirmed by the ground truth
  - Literature (PR #22, merged): `report/sections/related_work_B.md` with 12 verified sources (6 reviewed in detail, 6 as background); 11 entries in the Role B block of `references.bib`, [B9] shared with A
- **Next:** Role B report sections (twin model and Kalman correction, fault detection, control, results and limitations); presentation and demo with the team
- **Blocked by:** None
- **References added:** 12 / 3

### Role C – Infrastructure, Data & Visualization (Ceyda)
- **Current phase / step:** Phase 6 · Step 6.5 (Phase 1 and Phase 5 closed); next the demo rehearsal
- **Done:**
  - Phase 0 pull request #1 reviewed and approved; ownership of infrastructure files taken over (D-001)
  - InfluxDB 2.7 added to `docker-compose.yml` with healthcheck and `.env`-based setup (D-018)
  - `services/influx_writer/`: stores all nine contract topics, including `tank/telemetry/raw`; unit tests, hash-locked image (D-017), data model recorded (D-019)
  - D-014 and D-017 accepted
  - PR #5 merged (InfluxDB, `influx_writer`, D-018, D-019); SonarCloud findings fixed (D-020)
  - `simulator`, `network_impairment` and `fault_injection` (profile `experiment`) added to `docker-compose.yml` (D-015); `twin` and `control` added from the Role B snippets; simulator waits for a healthy relay
  - PR #7 and PR #8 merged (compose integration; `mock_publisher` SonarCloud fixes)
  - Node-RED dashboard (`nodered/`, D-026): live level chart with twin estimate, level gauge, pump state, residual, synchronization lag, twin health
  - PR #15 merged (dashboard, `RANDOM_SEED`); `RANDOM_SEED` passed to `simulator` and `network_impairment` for the experiment runner (open issue 13); D-024 accepted by C
  - `analysis/export_runs.py`: per-run CSV export from InfluxDB by the runner manifest, one file per topic with scenario time `t_s`
  - PR #17 merged (per-run CSV export, reviewed by A and B); PR #18 (fault detection, D-027) reviewed and approved, alerts checked against the `influx_writer` mapping
  - Dashboard alerts panel: active alerts with evidence, injected faults (ground truth), alert history, pop-up on `RAISED`; tables reset at the start of each scenario (PR #19 merged)
  - `analysis/metrics.py`: state error, synchronization lag, message loss, threshold violations, detection time, false alarms and precision per run and per scenario and network level, following PROJECT_PROMPT 5.5 and D-021; changed after the reviews of A and B (PR #20 merged)
  - Evaluation batch `evaluation_normal-N1-N2` (run by A, 60 of 60 runs `ok`): metrics checked against the export; `analysis/plots.py` draws the report figures (detection time, synchronization lag CDF, message loss, state error, example time series of S1–S3); figures in `report/figures/eval_*.png`; 51 unit tests in `analysis` (PR #25 merged, reviewed by A)
  - `report/sections/related_work_C.md`: 10 verified references on publish/subscribe and MQTT, Mosquitto, time-series storage, Node-RED prototyping, messaging protocol choice, IoT architecture, container performance and tail latency (PR #27, open issue 10)
  - `report/sections/evaluation_C.md`: metric definitions, check of every D-021 objective (all met), result tables for state error, detection and alerts, figure list (PR #28)
  - `report/sections/architecture_C.md`: architecture and five-layer mapping, messaging, Docker Compose deployment, InfluxDB data model, dashboard, analysis pipeline, technology stack table, security limitations; README diagram corrected (PR #30, reviewed by A)
  - Shared `ruff.toml` at the repository root (PR #31, open issue 5)
  - Reviews: PR #24, #26 and #29 (Role A report sections) approved; numbers checked against the evaluation archive and the Role A tests re-run
  - Phase 1 and Phase 5 closed (Section 1)
- **Next:** demo rehearsal with the team; final check of the Role C report sections against the rubric
- **Blocked by:** None
- **References added:** 10 / 3 (PR #27)

---

## 5. Integration Log

| Date | Phase | Result | Notes |
|---|---|---|---|
| 2026-11-29 | 0 | OK | Mosquitto healthy; mock telemetry round trip OK; PR #1 approved by B and C |
| 2026-11-30 | 1 | OK (mock data) | Mosquitto, InfluxDB and `influx_writer` up; 46 mock messages on `tank/telemetry`, `tank/telemetry/raw` and `alerts`: 45 written, 1 invalid message rejected, 0 write errors |
| 2026-11-30 | 4 | FAIL, then OK | Relay validation against D-022 (600 s per phase): run 1 with the observer on the Windows host failed one of 16 checks (host port forwarding, see D-022); run 2 in the Docker network passed all 16 (`relay_validation_20261130T170505Z`) |
| 2026-12-04 | 4 | OK | `main` at PR #8, all seven services from `docker-compose.yml`: normal network 0 of 119 lost, twin `sync_lag_ms` p95 3 ms; N1 21 of 299 lost (7.02 %), twin `missed_messages` 21, `sync_lag_ms` mean 203.8 ms, p95 247 ms; pump cycles under N1 |
| 2026-12-04 | 5 | OK | Pilot run with the experiment runner (`main` at PR #15): S1, seed 111, status `ok` after 903.5 s; `Random seed: 111` in the simulator; leak start and stop at 300 s and 600 s; network settings restored after the batch |
| 2026-12-05 | 5 | OK | Evaluation batch `evaluation_normal-N1-N2` (run by A): 60 of 60 runs `ok`; export and metrics complete; all D-021 objectives met |
| 2026-12-09 | 1 | OK | Phase 1 check on `main` at PR #31: `docker compose up -d --build` starts all services (Mosquitto and InfluxDB healthy); live level and twin estimate on the dashboard; new `tank_telemetry` and `twin_state` points in InfluxDB |
