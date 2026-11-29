# Digital Twin of a Smart Water Tank

**N22 – Digital Twin of a Smart Water Tank: Real-Time Synchronization, Virtual Pump Control and Fault Detection**

Internet of Things course project · Practical Implementation track

> **Status:** Phase 0 – Repository skeleton and interface contract (in review)

---

## Overview

This project implements a fully software-based IoT system in which a simulated water tank is continuously mirrored by a digital twin. The system synchronizes the tank's water level with its digital model in real time, controls a virtual pump through hysteresis-based feedback control, and detects when the physical system and its twin drift apart. Leaks, stuck sensors, pump failures, network delay and packet loss are injected on purpose, and their effect on synchronization and detection is measured quantitatively.

## Architecture

```
Tank Simulator ──telemetry──► [network impairment] ──► Mosquitto ──► Digital Twin ──► twin/state, alerts
      ▲                                                     │   └──► Control ──► pump/command ──► Tank Simulator
      │ fault commands                                      │
Fault Injection ────────────────────────────────────────────┘   └──► InfluxDB writer ──► InfluxDB ──► Node-RED dashboard
```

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
docker compose up -d
docker compose ps
```
The broker is ready when `wt-mosquitto` shows `(healthy)`. Further services are added in Phase 1.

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

Useful options: `--rate <msgs/s>`, `--count <n>`, `--loop`, `--keep-original` (do not replace `ts` and `seq`). The broker port is read from `MQTT_PORT` in `.env`.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `failed to connect to the docker API ... dockerDesktopLinuxEngine` | Docker Desktop is not running | Start Docker Desktop and wait until the engine status is *running* |
| `ports are not available ... 0.0.0.0:1883 ... forbidden by its access permissions` (Windows) | Port 1883 falls inside a range reserved by Hyper-V/WSL (`netsh interface ipv4 show excludedportrange protocol=tcp`) | Set a free port in your local `.env`, e.g. `MQTT_PORT=11883`, then `docker compose down` and `docker compose up -d`. Only your machine is affected; containers still use `mosquitto:1883`. |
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
- Interface changes require an issue and approval from all three members before `CONTRACT.md` is updated.

## Academic Integrity

All code in this repository is written by the team. No code is copied or cloned from existing projects. Third-party tools (Mosquitto, InfluxDB, Node-RED) are used as-is and are credited in the report.
