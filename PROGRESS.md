# Progress

> Each member edits **only their own role section** (Section 4). Sections 1–3 are updated at the end of each phase by the member who closes the phase, through a pull request.

**Final submission and presentation date:** TBD

---

## 1. Phase Status

| Phase | Scope | Owner(s) | Status | Closed on |
|---|---|---|---|---|
| 0 | Repository skeleton, interface contract, mock tools | All (skeleton built by A) | Done | 2026-11-29 |
| 1 | Walking skeleton (end-to-end data flow) | All | In progress | |
| 2 | Tank model, twin prediction, hysteresis control | A, B | In progress | |
| 3 | Fault injection and detection | A, B | In progress | |
| 4 | Network degradation (delay, loss) | A, C | In progress | |
| 5 | Experiments, metrics, plots | C (lead), all | Not started | |
| 6 | Report, presentation, demo | All | Not started | |

### Phase 0 – Definition of Done
- [x] Repository structure created
- [x] `CONTRACT.md` v0.1 drafted
- [x] `CONTRACT.md` approved by A, B and C
- [x] `config/tank_params.yaml` drafted
- [x] Docker Compose runs Mosquitto (healthy)
- [x] `samples/` and `tools/mock_publisher.py` validated against the contract
- [x] `PROGRESS.md` and `DECISIONS.md` created
- [x] Skeleton merged into `main` through a reviewed pull request (#1)

---

## 2. Requirement Traceability

Status values: `Not started` · `In progress` · `Done`. Evidence is a file, commit, pull request or figure.

### 2.1 Proposal commitments

| ID | Commitment | Status | Evidence |
|---|---|---|---|
| P1 | End-to-end pipeline: sensing (simulated), connectivity (MQTT), processing (twin, control), visualization/actuation (dashboard, virtual pump) | In progress | `CONTRACT.md` (PR #1); simulator → relay → `tank/telemetry` (PR #3); control service tested by B against the simulator |
| P2 | Containerized, reproducible deployment with Docker Compose | In progress | Mosquitto in `docker-compose.yml` (PR #1); Role A Dockerfiles and `services/simulator/compose.dev.yml` (PR #3, PR #4); hash-locked images (D-017, accepted by all) |
| P3 | Tank Simulator Service publishing telemetry every second | Done | `services/simulator/` (PR #3); 58 unit tests (PR #4) |
| P4 | Digital Twin Service comparing its model with incoming readings | Not started | |
| P5 | Control Service with hysteresis-based feedback control | Not started | |
| P6 | Fault Injection Service: leak, stuck sensor, pump failure, delay, packet loss | In progress | Leak, stuck sensor, pump failure: `services/fault_injection/`, `services/simulator/simulator/faults.py` (PR #4). Delay and loss: Phase 4, relay v1 in `services/network_impairment/` (D-022) |
| P7 | InfluxDB storage of telemetry, twin state and alerts | Not started | |
| P8 | Node-RED dashboard: level, pump state, twin deviation, alerts | Not started | |
| P9 | Automatic detection of leak, stuck sensor and pump failure | Not started | |
| P10 | Experiments under normal and degraded network conditions | In progress | Scenario set v1 S0–S3 with calibration and evaluation seeds (D-016, PR #4). Degraded network: Phase 4, scenarios N1–N3 (D-023) |
| P11 | Metric: state error between tank and twin | In progress | Ground truth on `tank/groundtruth` (D-004, PR #3); target in D-021; twin side: Role B |
| P12 | Metric: synchronization lag | In progress | `seq`, `ts` and `sync_lag_ms` defined in `CONTRACT.md` §1 and §3.4; target in D-021. Phase 4: live measurement of relay delay (Step 4.5) |
| P13 | Metric: threshold violations (overflow, dry-run) | In progress | `overflow` and `dry_run` flags in `tank/groundtruth` (PR #3) |
| P14 | Metric: fault detection time and false alarm rate | In progress | Authoritative fault times on `faults/events` (D-007, PR #4); targets in D-021; detection: Role B |
| P15 | Final report: architecture, tech stack, design justification, result graphs, limitations | In progress | `report/sections/related_work_A.md`, `DECISIONS.md` |
| P16 | Source code and live demo | Not started | |

### 2.2 Instructor requirements (practical implementation)

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| R1 | Working prototype demonstrating the end-to-end IoT pipeline | In progress | See P1 |
| R2 | System architecture, technology stack and justified design decisions | In progress | `README.md`, `CONTRACT.md`, `DECISIONS.md` (D-001 to D-021), `experiments/scenarios/README.md` |
| R3 | Evaluation criteria and experimental results | In progress | Metric definitions and targets (D-021); scenario set v1 (D-016); no results yet |
| R4 | Originality: no copied or cloned code | In progress | All code written by the team; SonarCloud analysis on every pull request (D-020) |

### 2.3 Rubric

| Criterion | Points | Status | Evidence |
|---|---|---|---|
| Problem Definition and Objectives | 10 | In progress | Measurable objectives proposed in D-021 (open issue 9) |
| Literature and Technical Background | 15 | In progress | `report/references.bib`: 7 verified entries, all from Role A (5 cited, 2 backup); B and C pending (open issue 10) |
| System Design and Methodology | 20 | In progress | `CONTRACT.md`, `DECISIONS.md`, tank model in `services/simulator/simulator/model.py`, `experiments/scenarios/README.md` |
| Implementation or Reproduction | 25 | In progress | PR #1, #2, #3, #4 merged; unit tests: simulator 58, relay 6, fault injection 23; 4/4 scenario files valid; Docker images for all Role A services |
| Experimental Evaluation | 15 | In progress | Scenario set v1 with separate calibration and evaluation seeds (D-016). Phase 4: network scenarios N1–N3 (D-023) and live validation of the relay (Step 4.5) |
| Originality and Technical Contribution | 10 | In progress | Own tank model, fault injection pipeline and network impairment relay; twin model: Role B |
| Final Presentation and Teamwork | 5 | In progress | Git history, pull request reviews (PR #1, #3, #4), this file |

---

## 3. Open Issues

| # | Issue | Owner | Status |
|---|---|---|---|
| 1 | Approve `CONTRACT.md` v0.1 and resolve its open questions (Section 5) | A, B, C | Closed |
| 2 | Choose the network impairment method (`DECISIONS.md` D-008) | A, C | Closed |
| 3 | Decide the control input: measured level or twin estimate (`DECISIONS.md` D-009) | B | Closed |
| 4 | Set the final submission and presentation date | All | Open |
| 5 | Shared ruff configuration at the repository root (suggested by B in PR #3) | C | In progress |
| 6 | Decide whether the SonarCloud quality gate is required for every pull request | All | Closed (D-020) |
| 7 | Accept D-016, D-017 and D-020 | B | Closed (accepted by B in the PR #4 review) |
| 8 | Agree on a state error target for the twin (Phase 2 DoD; proposal: MAE < 1 cm, max < 3 cm) | B | Closed (agreed by B in the PR #4 review for S0: MAE < 1 cm, max < 3 cm of `\|h_true − level_est_m\|`; B records the decision in her pull request) |
| 9 | Agree on measurable objectives: detection time per fault type, detection rate, false alarm rate, synchronization lag (proposal: D-021); fix them before any evaluation run | A, B | Open |
| 10 | Literature: at least 3 verified references per member, 8–10 in total (current: A 5 + 2 backup, B 0, C 0) | B, C | Open |
| 11 | Experiment runner: each run must start the simulator and the relay with the run seed (`RANDOM_SEED`) before the scenario is replayed; `fault_injection` only logs the seeds (raised by B in the PR #4 review) | A, C | Open (Phase 5) |

---

## 4. Role Sections

### Role A – Simulation & Fault (Hatice Kılıçer)
- **Current phase / step:** Phase 4 · Step 4.1 (network model D-022); next: relay v1
- **Done:**
  - Repository skeleton, `.gitattributes`, `.gitignore`, `README.md`
  - `CONTRACT.md` v0.1 draft and `config/tank_params.yaml`
  - Docker Compose with Mosquitto (healthcheck, configurable host port)
  - `samples/` (8 files) and `tools/mock_publisher.py`
  - `PROGRESS.md`, `DECISIONS.md`, pull request and issue templates
  - Phase 0 pull request #1 approved by B and C and merged
  - Literature review: 5 sources in `report/sections/related_work_A.md` and `report/references.bib` (PR #2)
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
  - Network impairment model proposed (D-022)
- **Next:** Phase 4 network model (D-022), relay v1 with delay, jitter and loss from `network/config`, relay healthcheck, network scenarios N1–N3 (D-023), live validation
- **Blocked by:** Role C adding `simulator`, `network_impairment` and `fault_injection` to `docker-compose.yml` (snippets in the service READMEs)
- **References added:** 5 / 3, plus 2 verified backups (`report/references.bib`, `report/sections/related_work_A.md`)

### Role B – Twin & Control (Esma)
- **Current phase / step:** Phase 1 · Step 1.6 (control and twin services in review)
- **Done:**
  - Phase 0: `CONTRACT.md` v0.1 reviewed and approved; D-009 (control input) decided
  - Reviews: PR #3 and PR #4 approved; D-014, D-016, D-017 and D-020 accepted; state error target for S0 agreed (MAE < 1 cm, max < 3 cm)
  - Control service (`services/control/`): hysteresis on the measured level, thresholds from `config/tank_params.yaml`, one command per switch with retry after 5 s, D-014 settings
  - Twin service (`services/twin/`): Euler prediction with nominal inflow, commanded pump state and measured outflow; residual, `seq` gap counting, restart detection, `sync_lag_ms`; publishes `twin/state` (CONTRACT 3.4)
  - 62 unit tests (control 30, twin 24, common 8), including a replay of `samples/` and a step-by-step check of the model against `samples/groundtruth.jsonl`
  - Hash-locked Docker images for both services (D-017); both containers tested together on `wt-iot-net` with mock telemetry
  - Shared runtime helpers in `services/common/` (`wt_common`: D-014 settings, logging, MQTT loop) used by both services; SonarCloud findings of PR #6 fixed
  - Closed-loop test on the host with the simulator and relay v0: control switched the pump ON at 0.5992 m and the level rose at about 6 mm/s
- **Next:** Phase 2 state correction for the twin (method recorded in `DECISIONS.md`) and the 30-minute S0 run; review D-021; literature references
- **Blocked by:** Role C adding `control` and `twin` to `docker-compose.yml` (snippets in `services/control/README.md` and `services/twin/README.md`)
- **References added:** 0 / 3

### Role C – Infrastructure, Data & Visualization (Ceyda)
- **Current phase / step:** Phase 1 · Step 1.2 (InfluxDB storage) done; next Step 1.3
- **Done:**
  - Phase 0 pull request #1 reviewed and approved; ownership of infrastructure files taken over (D-001)
  - InfluxDB 2.7 added to `docker-compose.yml` with healthcheck and `.env`-based setup (D-018)
  - `services/influx_writer/`: stores all nine contract topics, including `tank/telemetry/raw`; unit tests, hash-locked image (D-017), data model recorded (D-019)
  - D-014 and D-017 accepted
- **Next:** add `simulator`, `network_impairment` and `fault_injection` to `docker-compose.yml`; Node-RED live level dashboard; `ruff.toml`; state error and threshold violation script for Phase 2
- **Blocked by:** None
- **References added:** 0 / 3

---

## 5. Integration Log

| Date | Phase | Result | Notes |
|---|---|---|---|
| 2026-11-29 | 0 | OK | Mosquitto healthy; mock telemetry round trip OK; PR #1 approved by B and C |
| 2026-11-30 | 1 | OK (mock data) | Mosquitto, InfluxDB and `influx_writer` up; 46 mock messages on `tank/telemetry`, `tank/telemetry/raw` and `alerts`: 45 written, 1 invalid message rejected, 0 write errors |
