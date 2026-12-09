# System Architecture and Technology Stack – Role C (Messaging, Deployment, Storage, Visualization)

> **Author:** Role C (Ceyda Erginyürek) · **Status:** Draft for team review · **Basis:** `docker-compose.yml`, `CONTRACT.md`, the code on `main` (`services/influx_writer/`, `nodered/`, `analysis/`) and `DECISIONS.md`.
> This file is a working source for the *System Architecture* and *Technology Stack* parts of the *System Design and Methodology* and *Implementation* sections of the final report. It describes how the services are connected, deployed, stored and visualized, and why each technology was chosen. The internals of the simulator, fault injection, relay and experiment runner are in `design_A.md` and `implementation_A.md`; the twin, detection and control are in Role B's sections. Sources [C1]–[C10] are reviewed in `related_work_C.md`.

---

## 1. Architecture Overview

The system is a set of independent services that exchange JSON messages through one MQTT broker. No service calls another service directly: each one only publishes to and subscribes to the topics defined in `CONTRACT.md`. This is the space, time and synchronization decoupling of publish/subscribe [C1]: a new consumer, such as the database writer or the dashboard, is added without changing any publisher.

```mermaid
flowchart LR
    FI[fault_injection] -- faults/control --> SIM[simulator]
    FI -- network/config (retained) --> NI[network_impairment]
    SIM -- tank/telemetry/raw --> NI
    NI -- tank/telemetry --> TW[twin]
    NI -- tank/telemetry --> CT[control]
    CT -- pump/command --> SIM
    CT -- pump/command --> TW
    TW -- twin/state, alerts --> DB[(InfluxDB)]
    SIM -- tank/groundtruth, faults/events --> DB
    NI -- tank/telemetry --> DB
    TW -- twin/state, alerts --> DASH[Node-RED dashboard]
    NI -- tank/telemetry --> DASH
    SIM -- faults/events --> DASH
    FI -- network/config --> DASH
    DB -- CSV export --> AN[analysis: export, metrics, plots]
```

*Figure A-1 – Data flow between the services. Every arrow is an MQTT topic through the Mosquitto broker (not drawn); the arrows into InfluxDB go through `influx_writer`, which subscribes to all nine topics.*

Placed in the five-layer IoT reference model of [C8], the services form the following layers:

| Layer [C8] | Role in the layer | Our services |
|---|---|---|
| Objects (perception) | Sensors and actuators | `simulator` (tank, level sensor, pump) |
| Object abstraction | Transfer of the data | Mosquitto broker, `network_impairment` relay |
| Service management | Processing, decisions, storage | `twin`, `control`, `influx_writer`, InfluxDB |
| Application | Presentation to the user | Node-RED dashboard |
| Business | Analysis and evaluation of the system | `fault_injection` scenarios, experiment runner, `analysis/` |

Three design rules follow from the contract and shape the whole architecture:

1. **One message format.** MQTT carries bytes without a schema, so the clients must agree on the format in advance [C7]. Every payload carries the common envelope `schema_version`, `ts` (epoch ms), `source` and `seq` (`CONTRACT.md`, Section 1.1). `seq` makes loss measurable, `ts` makes lag measurable, and `source` lets subscribers separate publishers of the same topic.
2. **Observed and true data are separated.** The twin and the control service only see `tank/telemetry`, the impaired sensor stream; the true state travels on `tank/groundtruth` and is used only for evaluation (D-004).
3. **Only telemetry is impaired.** The relay sits between `tank/telemetry/raw` and `tank/telemetry` (D-008), so ground truth, commands and alerts stay reliable while the twin experiences delay and loss.

## 2. Messaging: MQTT with Eclipse Mosquitto

**Protocol.** MQTT 3.1.1 over TCP connects all services. Compared with CoAP, AMQP and HTTP, MQTT ranks highest for reliability and quality of service and has a small header, which fits many small devices reporting to a back-end [C7]; its weaker security and interoperability are addressed below and by the contract. MQTT also provides the hierarchical topic names, per-message QoS and unique client identifiers the contract relies on [C2].

**Quality of service (D-005).** Telemetry and twin state use QoS 0: a lost message stays lost, so the experiments measure the real effect of packet loss instead of hiding it behind retransmissions. Ground truth, pump commands, alerts, fault messages and network settings use QoS 1, because the evaluation and the control loop must not lose them. `network/config` is retained, so a relay that restarts receives the current impairment settings immediately; the experiment runner clears it before each run (D-024).

**Broker (D-002).** The official image `eclipse-mosquitto:2.0` is a widely used open-source broker with command-line clients for inspection [C3]. Its healthcheck subscribes to `$SYS/broker/uptime`, and every other service waits for it with `depends_on: condition: service_healthy`. EMQX and HiveMQ CE were rejected as heavier than needed for one tank. Every service connects with a fixed client ID equal to its service name (D-014). The broker is a single point of failure [C1]; for a single-host prototype this was accepted.

**Measured cost.** Under the normal network, the whole path from the simulator through the relay and the broker to the twin added a mean synchronization lag of 1.7–2.3 ms per scenario and a p95 of at most 3 ms in the evaluation (`metrics_summary.csv` of the evaluation batch; the p95 is also reported in `evaluation_A.md`, Section 5), so the broker does not limit the experiments.

## 3. Deployment: Docker Compose

All services are defined in one `docker-compose.yml` and run on one host in the bridge network `wt-iot-net`; inside it they reach each other by service name (`mosquitto:1883`, `influxdb:8086`).

| Service | Image / build | Owner | Host port | Health and start order |
|---|---|---|---|---|
| `mosquitto` | `eclipse-mosquitto:2.0` | C | `MQTT_PORT` (1883) | Healthcheck `mosquitto_sub $SYS/broker/uptime` |
| `influxdb` | `influxdb:2.7` | C | `INFLUX_PORT` (8086) | Healthcheck `influx ping` |
| `influx_writer` | `python:3.12-slim` build | C | – | After mosquitto and influxdb are healthy |
| `network_impairment` | `python:3.12-slim` build | A | – | Heartbeat healthcheck; after mosquitto |
| `simulator` | `python:3.12-slim` build | A | – | After the relay is healthy and the writer has started |
| `twin`, `control` | `python:3.12-slim` build (shared `services/common`) | B | – | After mosquitto |
| `nodered` | `nodered/node-red:5.0.9-24` build | C | `NODERED_PORT` (1880) | After mosquitto |
| `fault_injection` | `python:3.12-slim` build, profile `experiment` | A | – | One-shot job, only on demand |

**Start order.** The dependencies make the start reproducible: nothing is published before the broker accepts connections, and the simulator starts only after the relay can forward and the writer is running, so the first telemetry message is already stored. `fault_injection` belongs to the compose profile `experiment` and is not started by `docker compose up`; the experiment runner starts it once per run (D-024).

**Configuration.** Every Python service reads the same environment variables (`MQTT_HOST`, `MQTT_PORT`, `MQTT_CLIENT_ID`, `LOG_LEVEL`, `CONFIG_PATH`, D-014), and all physical parameters and thresholds come from `config/tank_params.yaml`, mounted read-only into the services that need it (D-010). Host ports, InfluxDB credentials and the time zone come from the local `.env` (template `.env.example`), so each member can move a port that Windows reserves without touching the shared files (D-003).

**Reproducible images.** All Python images install hash-locked, pre-built wheels only, so a later rebuild installs exactly the same packages (D-017) [A9]; the Node-RED image installs its packages with `npm ci` from a lock file with integrity hashes (D-026). Image tags are pinned (`eclipse-mosquitto:2.0`, `influxdb:2.7`, `nodered/node-red:5.0.9-24`, `python:3.12-slim`). All images built by the team run as non-root users.

**Overhead.** Containers add almost no CPU and memory overhead compared with native execution; Docker's NAT networking only matters at high packet rates [C9]. Our services exchange a few messages per second, and the measured end-to-end lag under the normal network (mean about 2 ms, p95 at most 3 ms) includes all container networking.

**State.** Named volumes keep the broker persistence (`mosquitto-data`), the database (`influxdb-data`, `influxdb-config`) and the Node-RED runtime files (`nodered-data`) across restarts. `docker compose down` keeps them; only `docker compose down -v` deletes the stored data.

## 4. Storage: InfluxDB and `influx_writer`

**Why a time-series database.** Every message is a timestamped measurement, and the evaluation reads the data of a run by its time window. A dedicated time-series management system is built for this access pattern [C4], and in a measured comparison InfluxDB was the fastest of five databases on time-aggregation queries, while PostgreSQL wrote single points faster [C5]. At our load of a few points per second either would have worked; InfluxDB 2.7 was chosen for its single container with a built-in web UI, automatic first-time setup from environment variables, a mature Python client and Node-RED support (D-018). InfluxDB 3 Core was rejected because it needs a separate UI container and limits long historical queries in its free edition. The organization `n22` and the bucket `water_tank` with infinite retention are created on first start from `.env`.

**Writer.** `influx_writer` subscribes to all nine contract topics with their contract QoS and turns each message into one point (D-019):

| Element | Rule | Example |
|---|---|---|
| Measurement | Topic with `/` replaced by `_` | `tank/telemetry/raw` → `tank_telemetry_raw` |
| Time | `ts × 10⁶ + (seq mod 10⁶)` ns: exact `ts` in ms, no overwrites of two messages in the same millisecond | – |
| Tags | Low-cardinality strings used for filtering: `schema_version`, `source`, `tank_id`, `type`, `state`, `severity`, `event`, `action`, `command`, `reason`, `health`, `fault_id` | `alerts` with `type=LEAK`, `state=RAISED` |
| Fields | Every other value, plus the receive time `received_ts`; `seq` and keys ending in `_seq`, `_ts`, `_ms`, `_count` as integers, other numbers as floats | `level_m`, `sync_lag_ms`, `telemetry_seq` |
| Nested values | Objects flattened with `_`; string lists joined and counted | `evidence_mean_residual_m`, `active_faults_count` |
| Invalid messages | Invalid JSON, non-finite numbers or a missing envelope field are logged, counted and skipped | – |

Integer and float types are fixed in the code because InfluxDB fixes a field's type at its first write. Points are written in batches of up to 500 or once per second (`INFLUX_FLUSH_INTERVAL_MS`), which is the write pattern that raised InfluxDB's throughput most in [C5]. The writer has no knowledge of experiment runs: the runner's manifest assigns the stored data to runs by their time windows (D-024), so the data model did not change when the experiments were added.

**Use of the data.** The database serves the development (inspection in the InfluxDB UI) and the offline evaluation. Real-time processing – the twin, detection and control – works on the MQTT stream, not on the database, which matches the limited stream processing of time-series databases [C4].

## 5. Visualization: Node-RED Dashboard

The dashboard is a Node-RED flow with FlowFuse Dashboard 2.0 (D-026); Node-RED's flow-based editor makes such monitoring prototypes fast to build and change [C6]. The original `node-red-dashboard` package was rejected because it is no longer maintained, and `uibuilder` because the front end would have had to be written by hand.

- **Live, not from the database.** The flow subscribes directly to `tank/telemetry`, `twin/state`, `alerts`, `faults/events` and `network/config`, so it shows the current state without a database round trip. It has no `mqtt out` node: the dashboard only observes and cannot disturb an experiment.
- **Content.** Page `/dashboard/tank` with three groups: *Water level* (chart of measured level and twin estimate, gauge with the dry-run and overflow limits), *Status* (pump state, residual, synchronization lag, twin health) and *Faults and alerts* (active alerts with their evidence, injected faults as ground truth, alert history, a pop-up on every raised alert). The tables reset at the start of each scenario.
- **Reproducible.** `nodered/flows.json` in the repository is the source of truth and is mounted into the container, so a change deployed in the editor is a change of the repository file and goes through review like code. The broker address comes from the environment (`${MQTT_HOST}`, `${MQTT_PORT}`).

The dashboard is a tool for development and the demonstration; it was not running during the experiment batches (`evaluation_A.md`, Section 1), and all reported numbers come from the stored data.

## 6. Analysis Pipeline

Three scripts in `analysis/` turn a batch of the experiment runner into the results of the report:

1. `export_runs.py` reads the manifest, queries InfluxDB for the time window of every valid run and writes one CSV file per topic with the scenario time `t_s` (zero at the `network/config` message of `fault_injection`).
2. `metrics.py` computes the metrics of D-021 per run and per scenario and network level (`evaluation_C.md`, Section 1).
3. `plots.py` draws the report figures in black and grey (`report/figures/eval_*.png`).

The scripts take only a batch name and refuse paths outside `experiments/results/` (a SonarCloud finding), are covered by 51 unit tests, and can be re-run at any time from the stored data.

## 7. Technology Stack Summary

| Concern | Choice | Version | Main alternatives | Reason | Decision / source |
|---|---|---|---|---|---|
| Messaging protocol | MQTT | 3.1.1 | CoAP, AMQP, HTTP | Publish/subscribe decoupling, per-topic QoS, small header | D-005; [C1], [C2], [C7] |
| Broker | Eclipse Mosquitto | 2.0 | EMQX, HiveMQ CE | Lightweight, standard, healthcheck with its own client | D-002; [C3] |
| Services | Python, paho-mqtt | 3.12, 2.1.0 | – | One language for all services; mature MQTT client | D-014 |
| Deployment | Docker Compose | Docker Engine 29 | Native processes, `tc netem` per container | Reproducible start order, one command for the stack, negligible overhead | D-002, D-015, D-017; [A9], [C9] |
| Time-series storage | InfluxDB | 2.7 | InfluxDB 3 Core, PostgreSQL/TimescaleDB | Time-window queries, built-in UI, automatic setup | D-018, D-019; [C4], [C5] |
| Database client | influxdb-client | 1.50.0 | – | Batched writes, Flux queries for the export | D-019 |
| Dashboard | Node-RED + FlowFuse Dashboard 2.0 | 5.0.9, 1.38.0 | Dashboard 1, uibuilder | Maintained, fast to prototype, flow kept in the repository | D-026; [C6] |
| Analysis | Python, matplotlib | 3.12+, 3.11.2 | – | Reproducible figures from the CSV export | – |
| Code quality | SonarCloud, pytest, ruff | – | – | Analysis of every pull request; unit tests without broker or Docker | D-020 |

## 8. Security and Limitations

The stack is a local research prototype, and several protections of a real deployment are intentionally absent:

- **No authentication or encryption.** The broker allows anonymous connections without TLS (D-002), and the Node-RED editor has no login. MQTT's own security is weak without these additions [C7], and prototyping stacks often leave access control open [C6]. A deployment would need broker users with topic ACLs, TLS and an editor login.
- **Development credentials.** The InfluxDB user, password and token in `.env.example` are local development values (D-018); the real `.env` is not committed.
- **Single host and single broker.** All services share one host and one broker, which is a single point of failure [C1]. The measured lag therefore contains no real network and no clock offsets between devices (`evaluation_A.md`, Section 6).
- **Telemetry only impaired.** Commands, alerts and ground truth always arrive; in a real network the control loop would also suffer from delay and loss.
- **Scale.** One tank and a few messages per second; scalability of the broker, writer and database was not evaluated.
