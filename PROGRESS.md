# Progress

> Each member edits **only their own role section** (Section 4). Sections 1–3 are updated at the end of each phase by the member who closes the phase, through a pull request.

**Final submission and presentation date:** TBD

---

## 1. Phase Status

| Phase | Scope | Owner(s) | Status | Closed on |
|---|---|---|---|---|
| 0 | Repository skeleton, interface contract, mock tools | All (skeleton built by A) | Done | 2026-11-29 |
| 1 | Walking skeleton (end-to-end data flow) | All | Not started | |
| 2 | Tank model, twin prediction, hysteresis control | A, B | Not started | |
| 3 | Fault injection and detection | A, B | Not started | |
| 4 | Network degradation (delay, loss) | A, C | Not started | |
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
| P1 | End-to-end pipeline: sensing (simulated), connectivity (MQTT), processing (twin, control), visualization/actuation (dashboard, virtual pump) | In progress | `docker-compose.yml`, `CONTRACT.md` |
| P2 | Containerized, reproducible deployment with Docker Compose | In progress | `docker-compose.yml` |
| P3 | Tank Simulator Service publishing telemetry every second | Done | `services/simulator/` (PR #3) |
| P4 | Digital Twin Service comparing its model with incoming readings | Not started | |
| P5 | Control Service with hysteresis-based feedback control | Not started | |
| P6 | Fault Injection Service: leak, stuck sensor, pump failure, delay, packet loss | In progress | Fault hooks in `services/simulator/simulator/model.py`; relay v0 in `services/network_impairment/` |
| P7 | InfluxDB storage of telemetry, twin state and alerts | Not started | |
| P8 | Node-RED dashboard: level, pump state, twin deviation, alerts | Not started | |
| P9 | Automatic detection of leak, stuck sensor and pump failure | Not started | |
| P10 | Experiments under normal and degraded network conditions | Not started | |
| P11 | Metric: state error between tank and twin | Not started | |
| P12 | Metric: synchronization lag | Not started | |
| P13 | Metric: threshold violations (overflow, dry-run) | Not started | |
| P14 | Metric: fault detection time and false alarm rate | Not started | |
| P15 | Final report: architecture, tech stack, design justification, result graphs, limitations | Not started | |
| P16 | Source code and live demo | Not started | |

### 2.2 Instructor requirements (practical implementation)

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| R1 | Working prototype demonstrating the end-to-end IoT pipeline | Not started | |
| R2 | System architecture, technology stack and justified design decisions | In progress | `README.md`, `DECISIONS.md` |
| R3 | Evaluation criteria and experimental results | Not started | |
| R4 | Originality: no copied or cloned code | In progress | All code written by the team |

### 2.3 Rubric

| Criterion | Points | Status | Evidence |
|---|---|---|---|
| Problem Definition and Objectives | 10 | Not started | |
| Literature and Technical Background | 15 | In progress | `report/references.bib` |
| System Design and Methodology | 20 | In progress | `CONTRACT.md`, `DECISIONS.md` |
| Implementation or Reproduction | 25 | In progress | |
| Experimental Evaluation | 15 | Not started | |
| Originality and Technical Contribution | 10 | Not started | |
| Final Presentation and Teamwork | 5 | In progress | Git history, this file |

---

## 3. Open Issues

| # | Issue | Owner | Status |
|---|---|---|---|
| 1 | Approve `CONTRACT.md` v0.1 and resolve its open questions (Section 5) | A, B, C | Closed |
| 2 | Choose the network impairment method (`DECISIONS.md` D-008) | A, C | Closed |
| 3 | Decide the control input: measured level or twin estimate (`DECISIONS.md` D-009) | B | Closed |
| 4 | Set the final submission and presentation date | All | Open |

---

## 4. Role Sections

### Role A – Simulation & Fault (Hatice Kılıçer)
- **Current phase / step:** Phase 1 · Step 1.6 (simulator and relay v0 in review, PR #3)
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
- **Next:** Phase 2 full control-cycle validation with the control service (B); Phase 3 fault injection service
- **Blocked by:** Role C adding `simulator` and `network_impairment` to `docker-compose.yml` (snippet in `services/simulator/README.md`)
- **References added:** 5 / 3 (`report/references.bib`, `report/sections/related_work_A.md`)

### Role B – Twin & Control (Esma)
- **Current phase / step:** Phase 0 · reviewing `CONTRACT.md`
- **Done:**
- **Next:**
- **Blocked by:**
- **References added:** 0 / 3

### Role C – Infrastructure, Data & Visualization (Ceyda)
- **Current phase / step:** Phase 1 · Step 1.2 (InfluxDB storage) done; next Step 1.3
- **Done:**
  - Phase 0 pull request #1 reviewed and approved; ownership of infrastructure files taken over (D-001)
  - InfluxDB 2.7 added to `docker-compose.yml` with healthcheck and `.env`-based setup (D-018)
  - `services/influx_writer/`: stores all nine contract topics, including `tank/telemetry/raw`; unit tests, hash-locked image (D-017), data model recorded (D-019)
  - D-014 and D-017 accepted
- **Next:** add `simulator`, `network_impairment` and `fault_injection` to `docker-compose.yml` after PR #4 is merged; Node-RED live level dashboard; `ruff.toml`; state error and threshold violation script for Phase 2
- **Blocked by:** PR #4 (for the compose integration of Role A services)
- **References added:** 0 / 3

---

## 5. Integration Log

| Date | Phase | Result | Notes |
|---|---|---|---|
| 2026-11-29 | 0 | OK | Mosquitto healthy; mock telemetry round trip OK; PR #1 approved by B and C |
| 2026-11-30 | 1 | OK (mock data) | Mosquitto, InfluxDB and `influx_writer` up; 46 mock messages on `tank/telemetry`, `tank/telemetry/raw` and `alerts`: 45 written, 1 invalid message rejected, 0 write errors |
