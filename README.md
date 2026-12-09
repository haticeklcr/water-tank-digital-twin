# Digital Twin of a Smart Water Tank

**N22 – Digital Twin of a Smart Water Tank: Real-Time Synchronization, Virtual Pump Control and Fault Detection**

Internet of Things course project · Practical Implementation track

> **Status:** Phase 0 complete · Phase 1 – Walking skeleton (in progress)

---

## Overview

This project implements a fully software-based IoT system in which a simulated water tank is continuously mirrored by a digital twin. The system synchronizes the tank's water level with its digital model in real time, controls a virtual pump through hysteresis-based feedback control, and detects when the physical system and its twin drift apart. Leaks, stuck sensors, pump failures, network delay and packet loss are injected on purpose, and their effect on synchronization and detection is measured quantitatively.

## Architecture

```
Fault Injection ── faults/control ──► Tank Simulator ── tank/telemetry/raw ──► Network Impairment
Fault Injection ── network/config ──► Network Impairment ── tank/telemetry ──► Digital Twin, Control
Control ── pump/command ──► Tank Simulator, Digital Twin
Digital Twin ── twin/state, alerts ──► Node-RED dashboard (live, read-only)
All topics ──► InfluxDB writer ──► InfluxDB ──► analysis (export, metrics, plots)
```
Every arrow is an MQTT topic through the Mosquitto broker. The detailed architecture and the reasons for each technology are in `report/sections/architecture_C.md`.

| Component | Technology | Responsibility | Owner |
|---|---|---|---|
| Tank Simulator | Python | Water-level physics, sensor telemetry, ground truth | Role A |
| Fault Injection | Python | Leak, stuck sensor and pump failure injection | Role A |
| Network Impairment | Python | Configurable delay and packet loss | Role A |
| Digital Twin | Python | State prediction, residuals, fault detection, alerts | Role B |
| Control | Python | Hysteresis-based virtual pump control | Role B |
| MQTT Broker | Eclipse Mosquitto | Messaging backbone | Role C |
| InfluxDB Writer | Python | Persists all topics as time-series data | Role C |
| Data Storage | InfluxDB | Telemetry, twin state, alerts | Role C |
| Dashboard | Node-RED | Live level, pump state, twin deviation, alerts | Role C |

## Repository Structure

```
water-tank-digital-twin/
├── config/                 Shared parameters (tank geometry, flows, thresholds)
├── services/
│   ├── simulator/
│   ├── fault_injection/
│   ├── network_impairment/
│   ├── twin/
│   ├── control/
│   └── influx_writer/
├── mosquitto/              Broker configuration
├── nodered/                Dashboard flows
├── samples/                Contract-compliant example messages
├── tools/                  Mock publisher and developer utilities
├── experiments/
│   ├── scenarios/          Experiment definitions
│   └── results/            Raw run outputs (not committed)
├── analysis/               Metric computation and plots
├── report/                 Final report sources, figures, references
├── CONTRACT.md             MQTT topics and payload schemas
├── DECISIONS.md            Design decision log
├── PROGRESS.md             Phase status and requirement traceability
└── PROJECT_PROMPT.md       Shared working rules for the team
```

## Quick Start

### Prerequisites
- Docker Desktop (running) with Docker Compose v2
- Python 3.11 or newer (only for local developer tools)
- Git

### Run the stack
```bash
git clone https://github.com/haticeklcr/water-tank-digital-twin.git
cd water-tank-digital-twin
cp .env.example .env
docker compose up -d --build
docker compose ps
```
The stack is ready when `wt-mosquitto` and `wt-influxdb` show `(healthy)` and the other containers are `Up`. The simulator publishes telemetry every second, the twin mirrors it, the control service switches the pump and the dashboard shows the live level.

| Container | Role |
|---|---|
| `wt-mosquitto` | MQTT broker |
| `wt-influxdb` | Time-series storage |
| `wt-influx-writer` | Stores every topic in InfluxDB |
| `wt-network-impairment` | Relays `tank/telemetry/raw` to `tank/telemetry` with configurable delay and loss |
| `wt-simulator` | Simulated tank: telemetry and ground truth |
| `wt-twin` | Digital twin: prediction, residual, `twin/state` and alerts |
| `wt-control` | Hysteresis control of the virtual pump (`pump/command`) |
| `wt-nodered` | Node-RED dashboard |

### Run an experiment scenario
`fault_injection` has the compose profile `experiment`, so `docker compose up` does not start it. It runs as a one-shot job against the running stack:

```bash
docker compose --profile experiment run --rm fault_injection
docker compose --profile experiment run --rm fault_injection --scenario /app/experiments/scenarios/s1_leak.yaml
```
The first command validates every scenario file and exits; the second runs scenario S1. Scenarios are described in `experiments/scenarios/README.md`.

| Service | Address on the host | Notes |
|---|---|---|
| Mosquitto | `localhost:<MQTT_PORT>` (default `1883`) | Anonymous access, development only |
| InfluxDB UI | `http://localhost:<INFLUX_PORT>` (default `8086`) | Log in with `INFLUX_ADMIN_USER` / `INFLUX_ADMIN_PASSWORD` from `.env`; data is in bucket `water_tank` |
| Dashboard | `http://localhost:<NODERED_PORT>/dashboard` (default `1880`) | Live level, twin estimate, pump state; see `nodered/README.md` |
| Node-RED editor | `http://localhost:<NODERED_PORT>` | No login, development only |

Every MQTT message is stored in InfluxDB by `influx_writer`; the data model is described in `services/influx_writer/README.md`.

### Developer tools (mock data)
Each member can develop against contract-compliant sample data without waiting for other services.

```bash
python -m venv .venv
# Windows: .venv\Scripts\python.exe   |   macOS/Linux: .venv/bin/python
.venv/bin/python -m pip install -r tools/requirements.txt
.venv/bin/python tools/mock_publisher.py --validate
.venv/bin/python tools/mock_publisher.py --file samples/telemetry.jsonl --loop
```

| Sample file | Topic |
|---|---|
| `samples/telemetry.jsonl` | `tank/telemetry` |
| `samples/groundtruth.jsonl` | `tank/groundtruth` |
| `samples/pump_command.jsonl` | `pump/command` |
| `samples/twin_state.jsonl` | `twin/state` |
| `samples/alerts.jsonl` | `alerts` |
| `samples/faults_control.jsonl` | `faults/control` |
| `samples/faults_events.jsonl` | `faults/events` |
| `samples/network_config.jsonl` | `network/config` |

Useful options: `--rate <msgs/s>`, `--count <n>`, `--loop`, `--keep-original` (do not replace `ts` and `seq`). The broker port is read from `MQTT_PORT` in `.env`. `--file` accepts only the sample files listed above (as a path inside `samples/` or by name, e.g. `--file telemetry`).

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `failed to connect to the docker API ... dockerDesktopLinuxEngine` | Docker Desktop is not running | Start Docker Desktop and wait until the engine status is *running* |
| `ports are not available ... 0.0.0.0:1883 ... forbidden by its access permissions` (Windows) | Port 1883 falls inside a range reserved by Hyper-V/WSL (`netsh interface ipv4 show excludedportrange protocol=tcp`) | Set a free port in your local `.env`, e.g. `MQTT_PORT=11883`, then `docker compose down` and `docker compose up -d`. Only your machine is affected; containers still use `mosquitto:1883`. |
| `ports are not available ... 8086` | Port 8086 is in use or reserved | Set `INFLUX_PORT=18086` in your local `.env` and open `http://localhost:18086` |
| `Set INFLUX_TOKEN in .env` (or another `INFLUX_*` variable) | Local `.env` was created from an older `.env.example` | Copy the new variables from `.env.example` into `.env` |
| InfluxDB rejects the login or token after `.env` was changed | Setup values only apply to an empty data volume | `docker compose down -v` (**deletes all stored data**), then `docker compose up -d` |
| Docker uses too much disk space | Unused images and build cache | `docker system prune -f` and `docker builder prune -f` |

## Evaluation Metrics

| Metric | Definition |
|---|---|
| State error | Absolute difference between the true tank level and the twin's estimate (MAE, RMSE, max) |
| Synchronization lag | Time between telemetry publication and twin update (mean, p95) |
| Threshold violations | Number and duration of overflow and dry-run events |
| Fault detection time | Time between fault start and the corresponding alert |
| False alarm rate | Alerts raised while no fault is active (per hour) |
| Message loss | Share of telemetry messages lost, derived from sequence numbers |

## Team

| Role | Member | Area |
|---|---|---|
| A – Simulation & Fault | Hatice Kılıçer | Tank simulator, fault injection, network impairment, experiment scenarios |
| B – Twin & Control | Esma (EsmaPlt) | Digital twin, fault detection, hysteresis control |
| C – Infrastructure, Data & Visualization | Ceyda (CeydaErginyurek) | Docker Compose, Mosquitto, InfluxDB, Node-RED, metrics and plots |

## Contributing

- `main` is protected. All work goes through feature branches named `feature/<a|b|c>-<short-topic>` and pull requests.
- Every pull request needs at least one approval from another team member.
- Commit messages follow Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`).
- Python code follows PEP 8, checked with the shared `ruff.toml` at the repository root: `pip install ruff==0.16.9`, then `ruff check .` (and `ruff check --fix .` for import order).
- Interface changes require an issue and approval from all three members before `CONTRACT.md` is updated.

## Academic Integrity

All code in this repository is written by the team. No code is copied or cloned from existing projects. Third-party tools (Mosquitto, InfluxDB, Node-RED) are used as-is and are credited in the report.
